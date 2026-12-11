"""More built-in abilities: weather, prayer times, reading documents, and Outlook email help.

Weather uses Open-Meteo and prayer times use AlAdhan (both free, no key). Documents are read on the PC
(Word, Excel, text, CSV); PDFs are read by Gemini with your key. Outlook works with the classic desktop
Outlook app; Tin only ever creates DRAFTS and opens them for you - it never sends email.
"""
import datetime
import os
import re
import zipfile

TOOLS = [
    {
        "name": "weather",
        "description": "Current weather and the next days' forecast for a city (default: the user's city).",
        "input_schema": {"type": "object", "properties": {"city": {"type": "string"}}},
    },
    {
        "name": "prayer_times",
        "description": "Today's (or another day's) Islamic prayer times for a city (default: the user's city). "
                       "Use for 'when is Fajr / Maghrib / salah'.",
        "input_schema": {"type": "object", "properties": {
            "city": {"type": "string"}, "country": {"type": "string"},
            "date": {"type": "string", "description": "YYYY-MM-DD, default today"}}},
    },
    {
        "name": "read_document",
        "description": "Read a document file (full path): PDF, Word .docx, Excel .xlsx, PowerPoint .pptx, .txt, "
                       ".csv, .md. Returns its text so you can summarise it, answer questions or pull out data. "
                       "Use find_files first if you don't know the path.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"},
                                                          "question": {"type": "string",
                                                                       "description": "optional: what to look for"}},
                         "required": ["path"]},
    },
    {
        "name": "outlook_inbox",
        "description": "List the newest emails in the user's Outlook inbox (sender, subject, time, unread).",
        "input_schema": {"type": "object", "properties": {"count": {"type": "integer"},
                                                          "unread_only": {"type": "boolean"}}},
    },
    {
        "name": "outlook_read",
        "description": "Read one email from the inbox list by its number (1 = newest).",
        "input_schema": {"type": "object", "properties": {"number": {"type": "integer"}}, "required": ["number"]},
    },
    {
        "name": "outlook_draft",
        "description": "Write an email DRAFT in Outlook and open it for the user to check and send themselves. "
                       "Give reply_to (inbox number) to reply to that email. Never claims to send.",
        "input_schema": {"type": "object", "properties": {
            "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
            "reply_to": {"type": "integer"}}, "required": ["body"]},
    },
]
NAMES = {t["name"] for t in TOOLS}


_CACHE = {}


def _cached(key, fn, minutes=30):
    import time

    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < minutes * 60:
        return hit[1]
    val = fn()
    if val and not val.startswith(("I couldn't", "That didn't")):
        _CACHE[key] = (time.time(), val)
    return val


def _http():
    import httpx

    return httpx.Client(timeout=httpx.Timeout(15, connect=8))


# ---------------------------------------------------------------- weather
WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "fog", 48: "fog", 51: "light drizzle",
       53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow",
       73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers", 95: "thunderstorm",
       96: "thunderstorm with hail", 99: "thunderstorm with hail"}


def weather(city):
    return _cached(("weather", city.lower()), lambda: _weather(city))


def _weather(city):
    with _http() as h:
        g = h.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}).json()
        if not g.get("results"):
            return f"I couldn't find a place called {city}."
        p = g["results"][0]
        w = h.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto", "forecast_days": 4,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()
    c = w.get("current", {})
    out = [f"{p['name']}, {p.get('country', '')}: now {c.get('temperature_2m')}°C (feels "
           f"{c.get('apparent_temperature')}°C), {WMO.get(c.get('weather_code'), 'mixed')}, humidity "
           f"{c.get('relative_humidity_2m')}%, wind {c.get('wind_speed_10m')} km/h."]
    d = w.get("daily", {})
    for i, day in enumerate(d.get("time", [])[:4]):
        name = "Today" if i == 0 else datetime.date.fromisoformat(day).strftime("%A")
        out.append(f"{name}: {d['temperature_2m_min'][i]}-{d['temperature_2m_max'][i]}°C, "
                   f"{WMO.get(d['weather_code'][i], 'mixed')}, rain chance {d['precipitation_probability_max'][i]}%.")
    return " ".join(out)


# ---------------------------------------------------------------- prayer times
def prayer_times(city, country, date=None):
    day = date or datetime.date.today().isoformat()
    full = _cached(("prayer", city.lower(), country.lower(), day), lambda: _prayer_raw(city, country, day), 180)
    if not full.startswith("Prayer times") or day != datetime.date.today().isoformat():
        return full
    # the "next prayer" part depends on the current time, so work it out fresh
    full = full.split(" Next:")[0]
    now = datetime.datetime.now().strftime("%H:%M")
    for n, t in re.findall(r"(Fajr|Dhuhr|Asr|Maghrib|Isha) (\d\d:\d\d)", full):
        if t > now:
            return f"{full} Next: {n} at {t}."
    m = re.search(r"Fajr (\d\d:\d\d)", full)
    return f"{full} Next: Fajr (tomorrow) at {m.group(1)}." if m else full


def _prayer_raw(city, country, day):
    try:
        dd = datetime.date.fromisoformat(day).strftime("%d-%m-%Y")
    except ValueError:
        dd = datetime.date.today().strftime("%d-%m-%Y")
    method = 5 if country.lower() in ("egypt", "eg", "مصر") else 3  # Egyptian General Authority / Muslim World League
    with _http() as h:
        r = h.get(f"https://api.aladhan.com/v1/timingsByCity/{dd}",
                  params={"city": city, "country": country, "method": method}).json()
    t = (r.get("data") or {}).get("timings")
    if not t:
        return f"I couldn't get prayer times for {city}, {country}."
    names = ["Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"]
    line = ", ".join(f"{n} {t[n][:5]}" for n in names if n in t)
    return f"Prayer times in {city} on {dd}: {line}."


# ---------------------------------------------------------------- documents
def _xml_text(data):
    data = re.sub(rb"</w:p>|</a:p>|<w:br/>|</w:tr>", b"\n", data)
    data = re.sub(rb"<w:tab/>|</w:tc>", b"\t", data)
    text = re.sub(rb"<[^>]+>", b"", data).decode("utf-8", "ignore")
    import html

    return html.unescape(text)


def _docx(path):
    with zipfile.ZipFile(path) as z:
        return _xml_text(z.read("word/document.xml"))


def _pptx(path):
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        return "\n\n".join(f"[Slide {i + 1}]\n" + _xml_text(z.read(n)).strip() for i, n in enumerate(slides))


def _xlsx(path, max_rows=400):
    import html

    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in re.findall(rb"<si>(.*?)</si>", z.read("xl/sharedStrings.xml"), re.S):
                shared.append(html.unescape(re.sub(rb"<[^>]+>", b"", si).decode("utf-8", "ignore")))
        wb = z.read("xl/workbook.xml").decode("utf-8", "ignore")
        names = re.findall(r'<sheet [^>]*name="([^"]+)"', wb)
        sheets = sorted((n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        out = []
        for i, sh in enumerate(sheets):
            out.append(f"[Sheet: {names[i] if i < len(names) else i + 1}]")
            xml = z.read(sh).decode("utf-8", "ignore")
            for n, row in enumerate(re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S)):
                if n >= max_rows:
                    out.append("... (more rows)")
                    break
                cells = []
                for attrs, body in re.findall(r"<c ([^>]*?)(?:/>|>(.*?)</c>)", row, re.S):
                    ref = re.search(r'r="([A-Z]+)\d+"', attrs)
                    v = re.search(r"<v>(.*?)</v>", body or "", re.S)
                    t = re.search(r"<t[^>]*>(.*?)</t>", body or "", re.S)
                    val = ""
                    if 't="s"' in attrs and v:
                        try:
                            val = shared[int(v.group(1))]
                        except (ValueError, IndexError):
                            val = v.group(1)
                    elif v:
                        val = v.group(1)
                    elif t:
                        val = html.unescape(t.group(1))
                    if val != "":
                        cells.append(f"{ref.group(1) if ref else ''}={val}")
                if cells:
                    out.append(" | ".join(cells))
        return "\n".join(out)


def _pdf_with_gemini(path, question, key, models):
    import base64

    import httpx

    with open(path, "rb") as f:
        data = f.read()
    if len(data) > 18 * 1024 * 1024:
        return "That PDF is too big to read in one go (over 18 MB)."
    ask = ("Extract the useful content of this PDF as plain text (headings, key points, tables as rows). "
           + (f"Focus on: {question}" if question else "Keep it under about 1500 words."))
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "application/pdf",
                                                     "data": base64.b64encode(data).decode("ascii")}},
                                    {"text": ask}]}],
            "generationConfig": {"maxOutputTokens": 4096}}
    last = ""
    for m in [m for m in models if m][:3]:
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                       headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(90, connect=10))
        if r.status_code == 200:
            parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        last = f"{r.status_code}"
    return f"I couldn't read the PDF right now ({last})."


def read_document(path, question, settings):
    path = os.path.expanduser((path or "").strip().strip('"'))
    if not os.path.isfile(path):
        return "That file doesn't exist. Use find_files to get the exact path."
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        key = settings.key_for("gemini") if settings else ""
        if not key:
            return "Reading PDFs needs a Google Gemini key (add one in Settings)."
        text = _pdf_with_gemini(path, question, key, [settings.model_for("gemini"), "gemini-3.8-flash",
                                                      "gemini-3.5-flash"])
    elif ext == ".docx":
        text = _docx(path)
    elif ext in (".xlsx", ".xlsm"):
        text = _xlsx(path)
    elif ext == ".pptx":
        text = _pptx(path)
    elif ext in (".txt", ".csv", ".md", ".log", ".json", ".xml", ".html", ".py"):
        with open(path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
    elif ext in (".doc", ".xls", ".ppt"):
        return "That's an old Office format. Open it and save it as .docx / .xlsx / .pptx, then ask again."
    else:
        return f"I can't read {ext} files."
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return "The document seems empty (or it's a scanned image)."
    limit = 30000
    return (f"Contents of {os.path.basename(path)}:\n" + text[:limit]
            + ("\n... (cut - the file is longer)" if len(text) > limit else ""))


# ---------------------------------------------------------------- Outlook (classic desktop app)
def _outlook(create=True):
    import comtypes.client

    try:
        app = comtypes.client.GetActiveObject("Outlook.Application")
    except Exception:
        if not create:
            raise
        app = comtypes.client.CreateObject("Outlook.Application")
    return app, app.GetNamespace("MAPI")


def _inbox_items():
    _app, ns = _outlook()
    items = ns.GetDefaultFolder(6).Items  # 6 = Inbox
    items.Sort("[ReceivedTime]", True)
    return items


def outlook_unread_count():
    """Unread emails in the inbox - only if Outlook is already open (never starts it)."""
    _app, ns = _outlook(create=False)
    return int(ns.GetDefaultFolder(6).UnReadItemCount)


def outlook_inbox(count=10, unread_only=False):
    items = _inbox_items()
    out, n = [], 0
    for i in range(1, min(items.Count, 200) + 1):
        it = items.Item(i)
        try:
            if unread_only and not it.UnRead:
                continue
            n += 1
            out.append(f"{i}. {'[unread] ' if it.UnRead else ''}{it.SenderName} - {it.Subject} "
                       f"({str(it.ReceivedTime)[:16]})")
        except Exception:
            continue
        if n >= max(1, min(int(count or 10), 30)):
            break
    return "Inbox:\n" + "\n".join(out) if out else "No emails found."


def outlook_read(number):
    it = _inbox_items().Item(int(number))
    body = (it.Body or "").strip()
    return (f"From: {it.SenderName} <{getattr(it, 'SenderEmailAddress', '')}>\nTo: {it.To}\nSubject: {it.Subject}\n"
            f"Received: {str(it.ReceivedTime)[:16]}\n\n{body[:8000]}")


def outlook_draft(to, subject, body, reply_to=None):
    app, _ns = _outlook()
    if reply_to:
        mail = _inbox_items().Item(int(reply_to)).Reply()
        mail.Body = body + "\n\n" + (mail.Body or "")
    else:
        mail = app.CreateItem(0)
        mail.To = to or ""
        mail.Subject = subject or ""
        mail.Body = body
    mail.Save()
    mail.Display(False)
    return "The draft is open in Outlook for the user to check and send. It has NOT been sent."


def run(name, inp, settings):
    city = inp.get("city") or (settings["city"] if settings else "Cairo")
    try:
        if name == "weather":
            return weather(city)
        if name == "prayer_times":
            country = inp.get("country") or (settings["country"] if settings else "Egypt")
            return prayer_times(city, country, inp.get("date"))
        if name == "read_document":
            return read_document(inp.get("path", ""), inp.get("question", ""), settings)
        if name.startswith("outlook_"):
            try:
                if name == "outlook_inbox":
                    return outlook_inbox(inp.get("count", 10), inp.get("unread_only", False))
                if name == "outlook_read":
                    return outlook_read(inp.get("number", 1))
                return outlook_draft(inp.get("to", ""), inp.get("subject", ""), inp.get("body", ""),
                                     inp.get("reply_to"))
            except Exception as e:  # noqa: BLE001
                return (f"Outlook isn't reachable ({str(e)[:80]}). This works with the classic Outlook desktop app "
                        "(not the 'new Outlook' or the website).")
    except Exception as e:  # noqa: BLE001
        return f"That didn't work: {str(e)[:150]}"
    return f"Unknown tool {name}."
