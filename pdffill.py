"""Paste or drop a PDF (or a photo of a worksheet) on Tin's bar -> Tin solves it and writes the answers
INSIDE the PDF, in blue, like a student would: on the blanks, next to the questions, circled choices.

- Answers are as short as possible, in basic words (the user asked for that).
- A new file "<name> - solved.pdf" is saved next to the original and opened. The original is never changed.
- Uses PyMuPDF to read where every line is and to write into the page. It is installed the first time this is
  used (one time, about 60 MB) - nothing else in Tin needs it.
- Scanned pages (pictures with no text) still work: Gemini looks at the page picture and says where to write.
"""
import base64
import json
import os
import re
import subprocess
import sys
import threading

INK = (0.08, 0.22, 0.85)   # blue pen
_INSTALL_LOCK = threading.Lock()


# ---------------- PyMuPDF, installed on first use ----------------
def have_fitz():
    try:
        import pymupdf  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        try:
            import fitz  # noqa: F401
            return True
        except Exception:  # noqa: BLE001
            return False


def ensure_fitz(say=None):
    if have_fitz():
        return
    with _INSTALL_LOCK:
        if have_fitz():
            return
        if say:
            say("Getting the PDF tool (one time only, about 60 MB)...")
        exe = sys.executable
        cand = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(cand):
            exe = cand
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        r = subprocess.run([exe, "-m", "pip", "install", "pymupdf", "--quiet", "--disable-pip-version-check"],
                           capture_output=True, text=True, timeout=900, creationflags=flags)
        import importlib
        importlib.invalidate_caches()
        if not have_fitz():
            raise RuntimeError("I couldn't install the PDF tool: " + (r.stderr or r.stdout or "")[-200:])


def _fitz():
    try:
        import pymupdf as fz
    except Exception:  # noqa: BLE001
        import fitz as fz
    return fz


# ---------------- clipboard: files copied in File Explorer ----------------
def clipboard_files():
    """Paths of files copied with Ctrl+C in File Explorer (CF_HDROP). [] if none."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    u, k, sh = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.shell32
    u.GetClipboardData.restype = wintypes.HANDLE
    sh.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    CF_HDROP = 15
    out = []
    if not u.IsClipboardFormatAvailable(CF_HDROP):
        return out
    if not u.OpenClipboard(None):
        return out
    try:
        h = u.GetClipboardData(CF_HDROP)
        if h:
            n = sh.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
            for i in range(min(n, 10)):
                ln = sh.DragQueryFileW(h, i, None, 0)
                buf = ctypes.create_unicode_buffer(ln + 1)
                sh.DragQueryFileW(h, i, buf, ln + 1)
                out.append(buf.value)
    finally:
        u.CloseClipboard()
    return out


def clipboard_image_pdf():
    """A screenshot / copied picture on the clipboard -> a temporary one-page PDF path (or None)."""
    try:
        from PIL import ImageGrab
        im = ImageGrab.grabclipboard()
    except Exception:  # noqa: BLE001
        return None
    if im is None or isinstance(im, list):
        return None
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Tin solved")
    os.makedirs(folder, exist_ok=True)
    import time
    path = os.path.join(folder, time.strftime("pasted %Y-%m-%d %H-%M-%S.pdf"))
    im.convert("RGB").save(path, "PDF", resolution=150)
    return path


SOLVABLE = (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp")


# ---------------- reading the PDF: every line and where it is ----------------
def _as_pdf(fz, path):
    """Pictures become a one-page PDF so they can be written on too."""
    if path.lower().endswith(".pdf"):
        return fz.open(path)
    img = fz.open(path)
    pdf = fz.open("pdf", img.convert_to_pdf())
    img.close()
    return pdf


def page_lines(page):
    lines = []
    d = page.get_text("dict")
    for b in d.get("blocks", []):
        for ln in b.get("lines", []):
            txt = "".join(s.get("text", "") for s in ln.get("spans", [])).strip()
            if not txt:
                continue
            size = max([s.get("size", 10) for s in ln.get("spans", [])] or [10])
            lines.append({"text": txt, "bbox": tuple(ln["bbox"]), "size": size})
    lines.sort(key=lambda l: (round(l["bbox"][1] / 3), l["bbox"][0]))
    return lines


PROMPT = (
    "You are filling in this document (worksheet, homework, test, form or questions) like a smart student "
    "with a blue pen. Answer EVERY question / blank / choice.\n"
    "STYLE: as FEW words as possible, BASIC simple words. One word or a number when that is enough. Short "
    "phrase otherwise. Maths: the final answer (add 1 short step only if the question asks to show work). "
    "Same language as the question. No full sentences unless the question needs one. Never repeat the question.\n"
    "Facts you can't know (the person's name, ID, signature, date) - leave them out.\n\n"
    "WHERE TO WRITE - each answer points at one line id from the list below (the line of the blank or "
    "question):\n"
    "- place 'blank': the line has a gap (____ or ..... or ( ) or an empty box) - the answer goes in the gap.\n"
    "- place 'circle': multiple choice - 'target' = the EXACT text of the right option as printed "
    "(e.g. 'b) 12' or 'True'), it gets circled. Give 'text' as '' for circle.\n"
    "- place 'tick': a checkbox/true-false where you tick - 'target' = the exact option text.\n"
    "- place 'right': short answer written after the question on the same line.\n"
    "- place 'below': longer answer written under the question (use the line id of the LAST line of the "
    "question).\n"
    "For pages listed as SCANNED (a picture, no line ids): give 'page' (1-based) and 'box' "
    "[ymin, xmin, ymax, xmax] on a 0-1000 scale of that page = the empty space where the answer goes "
    "(for circle: the box around the right option).\n"
    'Return JSON only: {"answers":[{"line":"P1L4","place":"blank","text":"Paris"}, '
    '{"line":"P1L9","place":"circle","target":"c) 24","text":""}, '
    '{"page":2,"box":[410,120,440,600],"place":"box","text":"7"}]}\n\n')


def _gemini_json(settings, parts):
    import pdfsolve

    out = pdfsolve._gemini(settings, parts, max_tokens=12000, timeout=180)
    out = re.sub(r"^```(?:json)?\s*|\s*```$", "", out.strip())
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        raise RuntimeError("the AI didn't give answers I could place.")
    txt = m.group(0)
    try:
        return json.loads(txt)
    except Exception:  # noqa: BLE001
        txt = re.sub(r",\s*([\]}])", r"\1", txt)  # trailing commas
        return json.loads(txt)


def ask_answers(settings, doc, pdf_bytes, extra=""):
    """One Gemini call: the PDF + where every line is -> a list of answers with where to write them."""
    listing, scanned, pages = [], [], []
    for pi, page in enumerate(doc):
        lines = page_lines(page)
        pages.append(lines)
        if len(lines) < 3:
            scanned.append(pi)
            listing.append(f"=== PAGE {pi + 1}: SCANNED (no line ids) ===")
            continue
        listing.append(f"=== PAGE {pi + 1} ===")
        for li, ln in enumerate(lines[:220]):
            listing.append(f"P{pi + 1}L{li}: {ln['text'][:160]}")
    text = "\n".join(listing)[:90000]
    parts = []
    if len(pdf_bytes) < 18 * 1024 * 1024:
        parts.append({"inline_data": {"mime_type": "application/pdf",
                                      "data": base64.b64encode(pdf_bytes).decode("ascii")}})
    for pi in scanned[:10]:  # a clear picture of each scanned page, so the boxes are right
        pix = doc[pi].get_pixmap(dpi=110)
        parts.append({"text": f"[Picture of page {pi + 1}]"})
        parts.append({"inline_data": {"mime_type": "image/jpeg",
                                      "data": base64.b64encode(pix.tobytes("jpg", jpg_quality=80)).decode("ascii")}})
    parts.append({"text": PROMPT + ("Also: " + extra + "\n\n" if extra else "") + "LINES:\n" + text})
    data = _gemini_json(settings, parts)
    return data.get("answers") or [], pages


# ---------------- writing into the page ----------------
_GAP = re.compile(r"_{3,}|\.{4,}|…{2,}|\(\s{1,}\)|\[\s{1,}\]")


def _html(text, size):
    from html import escape
    rtl = bool(re.search(r"[֐-ࣿ]", text))
    return (f'<div style="color:#1438D9;font-family:sans-serif;font-size:{size:.1f}px;line-height:1.08;'
            f'{"direction:rtl;text-align:right;" if rtl else ""}">{escape(text)}</div>')


def _write(fz, page, rect, text, size):
    """Text that shrinks to fit its box (Arabic/RTL fine)."""
    rect = fz.Rect(rect) & page.rect
    if rect.is_empty or rect.width < 6 or rect.height < 4:
        return False
    try:
        spare, scale = page.insert_htmlbox(rect, _html(text, size), scale_low=0.35)
        return spare >= 0
    except Exception:  # noqa: BLE001  (old PyMuPDF: plain text)
        return page.insert_textbox(rect, text, fontsize=size * 0.9, color=INK) >= 0


def _next_top(lines, li, x0, x1):
    """Top of the next line below line li that overlaps it sideways (where the free space ends)."""
    b = lines[li]["bbox"]
    best = None
    for j, ln in enumerate(lines):
        if j == li:
            continue
        o = ln["bbox"]
        if o[1] >= b[3] - 1 and o[0] < x1 and o[2] > x0:
            best = o[1] if best is None else min(best, o[1])
    return best


def _find(page, target, clip):
    if not target:
        return None
    fz = _fitz()
    for t in (target, target.strip(" .)"), re.sub(r"^\(?[a-dA-D1-9][\).:]\s*", "", target)):
        if not t:
            continue
        hits = page.search_for(t, clip=clip)
        if hits:
            r = hits[0]
            for h in hits[1:]:
                if abs(h.y0 - r.y0) < 2:
                    r |= h
            return r
    hits = page.search_for(target.split()[0], clip=clip) if target.split() else []
    return hits[0] if hits else None


def place_answer(fz, page, lines, a):
    text = str(a.get("text") or "").strip()
    place = str(a.get("place") or "right").lower()
    W = page.rect.width
    # scanned page: a box from the picture
    if a.get("box") and not a.get("line"):
        try:
            y0, x0, y1, x1 = [float(v) for v in a["box"][:4]]
        except Exception:  # noqa: BLE001
            return False
        R = fz.Rect(x0 / 1000 * W, y0 / 1000 * page.rect.height, x1 / 1000 * W, y1 / 1000 * page.rect.height)
        if place in ("circle", "tick") or not text:
            page.draw_oval(R + (-3, -2, 3, 2), color=INK, width=1.3)
            return True
        h = max(8.0, R.height)
        return _write(fz, page, R + (0, 0, 0, 2), text, min(13.0, h * 0.8))
    m = re.match(r"P(\d+)L(\d+)", str(a.get("line") or ""))
    if not m:
        return False
    li = int(m.group(2))
    if li >= len(lines):
        return False
    ln = lines[li]
    b = fz.Rect(ln["bbox"])
    size = max(7.0, min(12.0, ln["size"]))
    if place in ("circle", "tick"):
        r = _find(page, str(a.get("target") or ""), b + (-2, -3, 2, 3))
        if r is None:  # option on the next line(s)?
            r = _find(page, str(a.get("target") or ""), fz.Rect(0, b.y0 - 2, W, b.y1 + 60))
        if r is not None:
            if place == "tick":
                x, y = r.x0 - 4, (r.y0 + r.y1) / 2
                page.draw_polyline([(x - 7, y), (x - 4, y + 4), (x + 2, y - 5)], color=INK, width=1.6)
            else:
                page.draw_oval(r + (-4, -2.5, 4, 2.5), color=INK, width=1.4)
            return True
        text = text or str(a.get("target") or "")
        place = "right"
    if not text:
        return False
    if place == "blank":  # find the gap in the line and write on it
        for w in page.get_text("words", clip=b + (-1, -1, 1, 1)):
            if _GAP.search(w[4]):
                gap = fz.Rect(w[:4])
                R = fz.Rect(gap.x0 + 1, gap.y0 - size * 0.4, max(gap.x1, gap.x0 + 40), gap.y1 + 2)
                if _write(fz, page, R, text, size):
                    return True
                break
        place = "right"
    tw = fz.get_text_length(text, fontsize=size) + 6
    if place == "right" and b.x1 + 8 + tw < W - 18:
        R = fz.Rect(b.x1 + 8, b.y0 + 0.5, W - 18, b.y1 + 3)
        if _write(fz, page, R, text, size):
            return True
    # below the line, in the free space before the next line
    nt = _next_top(lines, li, b.x0, W - 18)
    bottom = min(page.rect.height - 10, (nt - 1) if nt else b.y1 + size * 4)
    if bottom - b.y1 < size * 0.8:  # no room under it: squeeze in the right margin of the line
        R = fz.Rect(max(b.x1 + 4, W * 0.62), b.y0 - 1, W - 8, b.y1 + 8)
        return _write(fz, page, R, text, size * 0.85)
    R = fz.Rect(b.x0 + 4, b.y1 + 0.5, W - 18, bottom)
    return _write(fz, page, R, text, size)


def solve_into_pdf(settings, path, extra="", say=None):
    ensure_fitz(say)
    fz = _fitz()
    doc = _as_pdf(fz, path)
    pdf_bytes = doc.tobytes() if not path.lower().endswith(".pdf") else open(path, "rb").read()
    if say:
        say(f"Solving {doc.page_count} page{'s' if doc.page_count != 1 else ''}...")
    answers, pages = ask_answers(settings, doc, pdf_bytes, extra)
    done = 0
    for a in answers:
        if not isinstance(a, dict):
            continue
        try:
            if a.get("line"):
                pi = int(re.match(r"P(\d+)", str(a["line"])).group(1)) - 1
            else:
                pi = int(a.get("page") or 1) - 1
        except Exception:  # noqa: BLE001
            continue
        if not 0 <= pi < doc.page_count:
            continue
        try:
            if place_answer(fz, doc[pi], pages[pi], a):
                done += 1
        except Exception:  # noqa: BLE001
            pass
    base = os.path.splitext(path)[0]
    out = base + " - solved.pdf"
    n = 2
    while os.path.exists(out):
        out = f"{base} - solved ({n}).pdf"
        n += 1
    try:
        doc.save(out, garbage=3, deflate=True)
    except Exception:  # noqa: BLE001  (a read-only folder: save to Documents)
        folder = os.path.join(os.path.expanduser("~"), "Documents", "Tin solved")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, os.path.basename(out))
        doc.save(out, garbage=3, deflate=True)
    doc.close()
    return out, done, len(answers)


# ---------------- from the bar ----------------
def run(app, path, extra=""):
    import pdfsolve

    pdfsolve._busy(app, "Solving " + os.path.basename(path)[:24])

    def say(msg):
        app.q.put(("call", lambda: app.island.set_detail(msg[:40])))

    def work():
        try:
            out, done, total = solve_into_pdf(app.settings, path, extra, say)
            try:
                os.startfile(out)
            except Exception:  # noqa: BLE001
                pass
            miss = f" ({total - done} I couldn't place)" if total > done else ""
            pdfsolve._done(app, f"Solved: {done} answers written in {os.path.basename(out)}{miss}. "
                                "Check them before you hand it in.", 9)
        except Exception as e:  # noqa: BLE001
            pdfsolve._done(app, f"I couldn't solve it: {e}")
    threading.Thread(target=work, daemon=True).start()


def paste(app):
    """Right-click the bar (or Ctrl+V in the command bar): solve the PDF / picture you copied."""
    files = [p for p in clipboard_files() if os.path.splitext(p)[1].lower() in SOLVABLE]
    if files:
        run(app, files[0])
        return True
    img = clipboard_image_pdf()
    if img:
        run(app, img)
        return True
    return False
