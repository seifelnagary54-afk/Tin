"""Drop a PDF on Tin's bar -> Tin answers / fills it in YOUR style -> a Word file next to the PDF.

- "Your style" is learned once from 2-5 documents you wrote (drop them on the bar and pick "Learn my style
  from these"). Tin writes a short style guide (tone, structure, headings, phrases, formatting, language) and keeps
  it in %APPDATA%\\NixBuddy\\my_style.md - you can read and edit it.
- Answering: the whole PDF goes to Gemini with your style guide. Facts it can't know (your names, dates, numbers)
  are left as [brackets] for you to fill in - it never makes them up.
- Drag & drop: Windows' own file-drop message on the bar at the top (no extra libraries).
"""
import base64
import os
import re
import threading
import zipfile
from xml.sax.saxutils import escape

STYLE_FILE = "my_style.md"


def _dir():
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "NixBuddy")


def style_text():
    try:
        with open(os.path.join(_dir(), STYLE_FILE), encoding="utf-8") as f:
            return f.read().strip()
    except Exception:  # noqa: BLE001
        return ""


# ---------------- Gemini with files ----------------
def _gemini(settings, parts, max_tokens=8000, timeout=150):
    import httpx

    key = settings.key_for("gemini")
    if not key:
        raise RuntimeError("This needs a Gemini key (Settings).")
    models = [m for m in dict.fromkeys([settings.model_for("gemini"), "gemini-3.8-flash", "gemini-3.5-flash",
                                        "gemini-2.5-flash"]) if m]
    body = {"contents": [{"parts": parts}], "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.4}}
    last = ""
    for m in models[:3]:
        try:
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                           headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(timeout, connect=10))
        except httpx.HTTPError as e:
            last = str(e)
            continue
        if r.status_code == 200:
            ps = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
            out = "".join(p.get("text", "") for p in ps if not p.get("thought")).strip()
            if out:
                return out
        last = f"{r.status_code}"
    raise RuntimeError(f"Gemini couldn't do it right now ({last}).")


def _file_part(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        with open(path, "rb") as f:
            data = f.read()
        if len(data) > 18 * 1024 * 1024:
            raise RuntimeError(f"{os.path.basename(path)} is too big (over 18 MB).")
        return {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(data).decode("ascii")}}
    if ext == ".docx":
        return {"text": f"[Document: {os.path.basename(path)}]\n" + docx_text(path)[:60000]}
    if ext in (".txt", ".md"):
        with open(path, encoding="utf-8", errors="ignore") as f:
            return {"text": f"[Document: {os.path.basename(path)}]\n" + f.read()[:60000]}
    raise RuntimeError(f"I can read PDF, Word (.docx) and text files - not {ext} files.")


def docx_text(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    import html as _h

    return _h.unescape(re.sub(r"<[^>]+>", "", xml))


# ---------------- 1. learn your style ----------------
STYLE_PROMPT = (
    "These documents were written by the user. Write a STYLE GUIDE that lets someone else write new documents exactly "
    "the way this user does. Cover, with short concrete examples taken from the documents:\n"
    "- Tone and voice (formal/direct, active/passive, first person or not)\n- Language(s) and spelling (UK/US)\n"
    "- Structure: how they open, order sections, number headings, close\n- Typical headings and section names\n"
    "- Sentence length, use of bullets / numbered lists / tables\n- Recurring phrases, terminology and abbreviations "
    "(e.g. company/industry terms)\n- How they state findings, actions, responsibilities and dates\n"
    "- Formatting habits (bold, capitals, units, date format)\nMax ~350 words. Output only the guide, in Markdown.")


def learn_style(settings, paths):
    parts = [_file_part(p) for p in paths[:5]] + [{"text": STYLE_PROMPT}]
    guide = _gemini(settings, parts, max_tokens=2000)
    os.makedirs(_dir(), exist_ok=True)
    with open(os.path.join(_dir(), STYLE_FILE), "w", encoding="utf-8") as f:
        f.write(f"<!-- Learned from: {', '.join(os.path.basename(p) for p in paths[:5])} -->\n{guide}\n")
    return guide


# ---------------- 2. answer a document in your style ----------------
SOLVE_PROMPT = (
    "The attached document is a work document for the user (a form, questionnaire, checklist, audit, assessment, "
    "report template or list of questions). Complete it the way THE USER would - follow their style guide below.\n"
    "- Go through it in order, keeping its own section names / question numbers as headings.\n"
    "- Answer every question and fill every field with a real, professional, specific answer.\n"
    "- For facts you cannot know (names, dates, reference numbers, measurements, signatures, company-specific "
    "figures) write a clear placeholder in square brackets, e.g. [date of inspection] - never invent them.\n"
    "- Use tables where the document has tables.\n"
    "Output Markdown only: '# ' title, '## ' / '### ' headings, '- ' bullets, Markdown tables, **bold**.\n\n"
    "THE USER'S STYLE GUIDE:\n")


def solve(settings, pdf_path, extra=""):
    guide = style_text() or "(No style guide yet - write in a clear, professional, concise style.)"
    md = _gemini(settings, [_file_part(pdf_path), {"text": SOLVE_PROMPT + guide + (f"\n\nAlso: {extra}" if extra else "")}])
    md = re.sub(r"^```(?:markdown)?\s*|\s*```$", "", md.strip())
    base = os.path.splitext(pdf_path)[0]
    out = base + " - answered.docx"
    n = 2
    while os.path.exists(out):
        out = f"{base} - answered ({n}).docx"
        n += 1
    write_docx(md, out)
    return out


# ---------------- a small Word (.docx) writer (no extra libraries) ----------------
def _runs(text):
    out = []
    for i, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if not part:
            continue
        b = "<w:rPr><w:b/></w:rPr>" if i % 2 else ""
        out.append(f'<w:r>{b}<w:t xml:space="preserve">{escape(part)}</w:t></w:r>')
    return "".join(out)


def _p(text, style=None, bidi=False):
    ppr = ""
    if style or bidi:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:bidi/>" if bidi else "") + "</w:pPr>"
    return f"<w:p>{ppr}{_runs(text)}</w:p>"


def write_docx(md, path):
    body, table = [], []

    def flush_table():
        rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table
                if not re.fullmatch(r"\|?\s*:?-{2,}.*", r.strip())]
        table.clear()
        if not rows:
            return
        cols = max(len(r) for r in rows)
        x = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/>'
             '<w:tblBorders><w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/><w:bottom w:val="single" '
             'w:sz="4"/><w:right w:val="single" w:sz="4"/><w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" '
             'w:sz="4"/></w:tblBorders></w:tblPr>']
        for ri, r in enumerate(rows):
            x.append("<w:tr>")
            for ci in range(cols):
                t = r[ci] if ci < len(r) else ""
                shade = '<w:tcPr><w:shd w:val="clear" w:fill="E8EEFF"/></w:tcPr>' if ri == 0 else ""
                x.append(f"<w:tc>{shade}{_p(('**' + t + '**') if ri == 0 and t else t)}</w:tc>")
            x.append("</w:tr>")
        x.append("</w:tbl>")
        body.append("".join(x))
        body.append(_p(""))

    for ln in md.splitlines():
        s = ln.rstrip()
        if s.strip().startswith("|"):
            table.append(s)
            continue
        if table:
            flush_table()
        ar = bool(re.search(r"[؀-ۿ]", s))
        m = re.match(r"^(#{1,3})\s+(.*)", s)
        if m:
            body.append(_p(m.group(2), {1: "Title", 2: "Heading1", 3: "Heading2"}[len(m.group(1))], ar))
        elif re.match(r"^\s*[-*•]\s+", s):
            body.append(_p("•  " + re.sub(r"^\s*[-*•]\s+", "", s), "ListParagraph", ar))
        elif re.match(r"^\s*\d+[.)]\s+", s):
            body.append(_p(s.strip(), "ListParagraph", ar))
        elif s.strip():
            body.append(_p(s.strip(), None, ar))
        else:
            body.append(_p(""))
    if table:
        flush_table()
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>' + "".join(body) +
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" '
           'w:left="1134" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr></w:body></w:document>')

    def style(sid, name, size, bold=False, color=None, before=0, after=120):
        c = f'<w:color w:val="{color}"/>' if color else ""
        return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="Normal"/>'
                f'<w:qFormat/><w:pPr><w:spacing w:before="{before}" w:after="{after}"/></w:pPr><w:rPr>'
                f'{"<w:b/>" if bold else ""}{c}<w:sz w:val="{size}"/></w:rPr></w:style>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
              '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Arial"/>'
              '<w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="100" w:line="264" '
              'w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              + style("Title", "Title", 36, True, "1F3A8A", 0, 200)
              + style("Heading1", "heading 1", 28, True, "1F3A8A", 240, 100)
              + style("Heading2", "heading 2", 24, True, "2D4FB0", 180, 80)
              + '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/>'
                '<w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="360"/></w:pPr></w:style>'
              + '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblCellMar>'
                '<w:left w:w="100" w:type="dxa"/><w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
              '</w:styles>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/'
          'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
          'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/'
          'document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
          'wordprocessingml.styles+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.'
            'org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    drels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.'
             'org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
             'officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/_rels/document.xml.rels", drels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)


# ---------------- drag & drop onto a window (Windows' WM_DROPFILES) ----------------
_KEEP = []  # (keep the callbacks alive)


def accept_drops(tk_window, on_files):
    """Let files be dropped on this window. on_files(list_of_paths) runs on the UI thread."""
    import ctypes
    from ctypes import wintypes

    import winutil

    hwnd = winutil.hwnd_of(tk_window)
    shell, comctl, u = ctypes.windll.shell32, ctypes.windll.comctl32, ctypes.windll.user32
    shell.DragAcceptFiles(hwnd, True)
    # let Explorer (a normal-rights app) drop onto us even if Windows is strict about message filtering
    for msg in (0x0233, 0x004A, 0x0049):  # WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA
        try:
            u.ChangeWindowMessageFilterEx(hwnd, msg, 1, None)
        except Exception:  # noqa: BLE001
            pass
    LRESULT = ctypes.c_ssize_t
    PROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                              ctypes.c_size_t, ctypes.c_size_t)
    comctl.DefSubclassProc.restype = LRESULT
    comctl.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    shell.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell.DragFinish.argtypes = [wintypes.HANDLE]

    def proc(h, msg, wp, lp, _id, _data):
        if msg == 0x0233:  # WM_DROPFILES
            try:
                n = shell.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                paths = []
                for i in range(min(n, 10)):
                    ln = shell.DragQueryFileW(wp, i, None, 0)
                    buf = ctypes.create_unicode_buffer(ln + 1)
                    shell.DragQueryFileW(wp, i, buf, ln + 1)
                    paths.append(buf.value)
                shell.DragFinish(wp)
                tk_window.after(10, lambda p=paths: on_files(p))
            except Exception:  # noqa: BLE001
                pass
            return 0
        return comctl.DefSubclassProc(h, msg, wp, lp)
    cb = PROC(proc)
    _KEEP.append(cb)
    comctl.SetWindowSubclass(hwnd, cb, 0xD0B, 0)


# ---------------- what happens when you drop files ----------------
def on_drop(app, paths):
    """Ask what to do with the dropped file(s)."""
    from learn import SuggestCard

    import pdffill

    pics = [p for p in paths if os.path.splitext(p)[1].lower() in pdffill.SOLVABLE and not p.lower().endswith(".pdf")]
    docs = [p for p in paths if os.path.splitext(p)[1].lower() in (".pdf", ".docx", ".txt", ".md")]
    if pics and not docs:
        pdffill.run(app, pics[0])
        return
    if not docs:
        app.bubble.say("Drop a PDF or Word file on the bar and I'll work on it.", 5)
        return
    names = ", ".join(os.path.basename(p) for p in docs[:3])
    pdfs = [p for p in docs if p.lower().endswith(".pdf")]
    buttons = []
    if pdfs:
        buttons.append(("Solve it in the PDF", lambda: pdffill.run(app, pdfs[0]), True))
        buttons.append(("Answer it in my style (Word)", lambda: _run_solve(app, pdfs[0]), False))
        buttons.append(("What am I agreeing to?", lambda: app._read_file_question(pdfs[0]), False))
    buttons.append(("Learn my style from " + ("these" if len(docs) > 1 else "this"), lambda: _run_learn(app, docs), not pdfs))
    buttons.append(("Cancel", None, False))
    hint = "" if style_text() else "\n(I haven't learned your style yet - first drop 2-3 documents YOU wrote and pick \"Learn my style\".)"
    SuggestCard(app, f"{names}\nWhat should I do with it?{hint}", buttons, seconds=40)


def _busy(app, label):
    app.island.set_state("thinking")
    app.island.set_detail(label)
    app.buddy.set_state("thinking")


def _done(app, msg, secs=6):
    def ui():
        app.island.set_state("idle")
        app.buddy.set_state("idle")
        app.window.add("pip", msg)
        app.bubble.say(msg, secs)
    app.q.put(("call", ui))


def _run_learn(app, paths):
    _busy(app, "Learning your style")

    def work():
        try:
            learn_style(app.settings, paths)
            _done(app, f"Learned your writing style from {len(paths)} document{'s' if len(paths) > 1 else ''}. "
                       "Now drop a PDF and pick \"Answer it in my style\". (You can read or edit the guide: "
                       f"{os.path.join(_dir(), STYLE_FILE)})", 9)
        except Exception as e:  # noqa: BLE001
            _done(app, f"I couldn't learn from those: {e}")
    threading.Thread(target=work, daemon=True).start()


def _run_solve(app, pdf):
    _busy(app, "Answering " + os.path.basename(pdf)[:24])

    def work():
        try:
            out = solve(app.settings, pdf)
            os.startfile(out)
            note = "" if style_text() else " (in a clean professional style - teach me yours to make it sound like you)"
            _done(app, f"Done{note}: {os.path.basename(out)} is next to the PDF. Fill in the [brackets] and check it "
                       "before you send it.", 9)
        except Exception as e:  # noqa: BLE001
            _done(app, f"I couldn't answer it: {e}")
    threading.Thread(target=work, daemon=True).start()
