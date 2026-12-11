"""Find and open files by describing them: "find the PDF I downloaded yesterday about tenders",
"open the Excel file from last week called budget", "where is my presentation about safety".

parse(text) -> a job that searches Desktop / Downloads / Documents / Pictures / Videos / Music, opens the best match
and says what it found - or None when the request isn't about finding a file.
"""
import os
import re
import time

TYPES = {
    "pdf": [".pdf"], "pdfs": [".pdf"],
    "word": [".docx", ".doc"], "doc": [".docx", ".doc"], "docx": [".docx", ".doc"], "document": [".docx", ".doc", ".pdf"],
    "excel": [".xlsx", ".xls", ".xlsm", ".csv"], "spreadsheet": [".xlsx", ".xls", ".xlsm", ".csv"],
    "sheet": [".xlsx", ".xls", ".xlsm", ".csv"], "workbook": [".xlsx", ".xls", ".xlsm"],
    "powerpoint": [".pptx", ".ppt"], "presentation": [".pptx", ".ppt", ".pdf"], "slides": [".pptx", ".ppt"],
    "deck": [".pptx", ".ppt"],
    "photo": [".jpg", ".jpeg", ".png", ".heic", ".webp"], "picture": [".jpg", ".jpeg", ".png", ".heic", ".webp"],
    "image": [".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif"], "screenshot": [".png", ".jpg"],
    "video": [".mp4", ".mov", ".mkv", ".avi"], "zip": [".zip", ".rar", ".7z"], "song": [".mp3", ".m4a", ".wav"],
    "file": [], "files": [],
}
WHEN = {"today": 1, "yesterday": 2, "this week": 7, "last week": 14, "recently": 7, "this month": 31,
        "last month": 62, "the other day": 5}
WHERE = {"downloaded": "Downloads", "downloads": "Downloads", "download": "Downloads", "desktop": "Desktop",
         "documents": "Documents", "pictures": "Pictures", "photos": "Pictures", "videos": "Videos", "music": "Music"}
STOP = set("""a an the my i me it that this of from in on at to for with about called named find open search show
where is are was get look up file files folder please can you could which one ones some last recent latest new
newest saved put made got downloaded download desktop documents pictures photos videos music today yesterday week
month recently other day and or""".split()) | set(TYPES)
VERB = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(find|search(?: for)?|where(?:'s| is| are)|look for|open|"
                  r"show me|get me|دور على|فين|افتح)\b", re.I)
ROOTS = ("Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music")


def _roots():
    home = os.path.expanduser("~")
    out = []
    for name in ROOTS:
        p = os.path.join(home, name)
        od = os.path.join(home, "OneDrive", name)  # Windows often keeps Desktop/Documents in OneDrive
        for q in (p, od):
            if os.path.isdir(q) and q not in out:
                out.append(q)
    return out


def describe(text):
    """(extensions, days, folder, keywords) from your words, or None if it isn't a file request."""
    t = (text or "").strip().lower().rstrip(".?!")
    vm = VERB.match(t)
    if not vm:
        return None
    words = re.findall(r"[\w.+-]+", t)
    exts = []
    for w in words:
        if w in TYPES:
            exts += TYPES[w]
    if not exts and not ({"file", "files", "document"} & set(words)):
        if vm.group(1).startswith(("open", "show", "get", "افتح")):
            return None  # "open YouTube" etc. are handled elsewhere
        if not re.search(r"\b(downloaded|saved|my)\b", t):
            return None
    days = None
    for k, v in WHEN.items():
        if k in t:
            days = v
            break
    folder = None
    for k, v in WHERE.items():
        if re.search(r"\b" + k + r"\b", t):
            folder = v
            break
    m = re.search(r"\b(?:about|called|named|titled|with|for|on)\s+(.+)$", t)
    pool = m.group(1) if m else t
    keys = [w for w in re.findall(r"[\w-]+", pool) if w not in STOP and len(w) > 1 and not w.isdigit()]
    # "tenders" should find "Tender_Review.pdf": match the singular too
    keys = [k[:-1] if len(k) > 4 and k.endswith("s") and not k.endswith("ss") else k for k in keys]
    if not exts and not keys:
        return None  # too vague to guess ("open the file on my desktop"): let the AI look at the screen
    if (vm.group(1).startswith(("open", "show", "get", "افتح")) and not keys and not days and not folder
            and not re.search(r"\b(latest|last|newest|recent|file)\b", t)):
        return None  # "open Excel" means the app, not your newest spreadsheet
    return sorted(set(exts)), days, folder, keys[:6]


def search(exts, days, folder, keys, limit=40):
    roots = [r for r in _roots() if not folder or os.path.basename(r) == folder] or _roots()
    cutoff = time.time() - days * 86400 if days else None
    found, seen = [], 0
    for root in roots:
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d not in ("node_modules", "AppData", ".venv")]
            if dirpath.count(os.sep) - root.count(os.sep) > 4:
                dirs[:] = []
            for f in files:
                seen += 1
                if seen > 80000:
                    break
                low = f.lower()
                if exts and os.path.splitext(low)[1] not in exts:
                    continue
                hits = sum(1 for k in keys if k in low)
                if keys and not hits:
                    continue
                p = os.path.join(dirpath, f)
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if cutoff and mt < cutoff:
                    continue
                found.append((hits, mt, p))
    found.sort(key=lambda x: (-x[0], -x[1]))
    return found[:limit]


def _ago(mt):
    d = (time.time() - mt) / 86400
    if d < 1:
        return "today"
    if d < 2:
        return "yesterday"
    return f"{int(d)} days ago"


def parse(text):
    spec = describe(text)
    if not spec:
        return None
    exts, days, folder, keys = spec

    def job():
        res = search(exts, days, folder, keys)
        if not res and days:  # nothing in that time: look a bit further back
            res = search(exts, days * 4, folder, keys)
        if not res:
            what = " ".join(keys) or "that"
            return f"I couldn't find a file for {what}."
        _hits, mt, best = res[0]
        try:
            os.startfile(best)
        except Exception:  # noqa: BLE001
            return f"Found {os.path.basename(best)} but couldn't open it. It's in {os.path.dirname(best)}."
        where = os.path.basename(os.path.dirname(best))
        msg = f"Opening {os.path.basename(best)} ({where}, {_ago(mt)})."
        others = [os.path.basename(p) for _h, _m, p in res[1:3]]
        if others:
            msg += " Also found: " + ", ".join(others) + "."
        return msg
    return job
