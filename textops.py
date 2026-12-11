"""Smart paste, Fix what I typed, and Text from a picture.

- Smart paste:  "paste as a table", "paste as bullets", "paste it cleaner", "paste in English", "paste as an email"
  Takes what you copied, reshapes it with the AI, and pastes it where your cursor is. Tables and lists are pasted
  as REAL tables/lists in Word, Outlook and Excel (rich clipboard), and as plain text everywhere else.
- Fix what I typed: "fix what I typed", "fix my spelling", "صحح اللي كتبته" - corrects the highlighted text, or the
  current line if nothing is highlighted, and types the corrected version over it.
- Text from a picture: "copy the text from this picture" - drag a box around it (or use an image you copied);
  the text goes on your clipboard.
"""
import html
import re

# ---------------- what you asked for ----------------
_PASTE = re.compile(r"^\W*(?:please\s+|can you\s+)?paste\s+(?:it|this|that|what i copied)?\s*(?:as|in|into)?\s*(?:a|an)?\s*"
                    r"(.+?)\s*[.!?]*$|^\W*الصق(?:ه|ها)?\s+(.+)$", re.I)
_SHAPES = [
    (r"\btables?\b|جدول", "table",
     "Turn this into a clear table. Output ONLY a Markdown table (header row, then rows). Keep every fact."),
    (r"\bnumbered\b|\bsteps\b|خطوات", "numbered",
     "Turn this into a numbered list of short steps. Output ONLY the list, one item per line, each starting with '1.', '2.'..."),
    (r"\bbullets?\b|\blist\b|نقاط|قائمة", "bullets",
     "Turn this into a short bullet list. Output ONLY the list, one item per line, each starting with '- '."),
    (r"\bemail\b|\bmail\b|ايميل|إيميل", "plain",
     "Rewrite this as a short, polite, professional email (greeting, body, sign-off placeholder). Keep the language."),
    (r"\bformal\b|\bprofessional\b|رسمي", "plain",
     "Rewrite this in a formal, professional tone. Keep the meaning and language."),
    (r"\bshort(er)?\b|\bsummar|اختصر|ملخص", "plain",
     "Summarise this briefly, keeping the key facts. Keep the language."),
    (r"\benglish\b|انجليزي|إنجليزي", "plain",
     "Translate this into natural, professional English. Output only the translation."),
    (r"\barabic\b|عربي", "plain",
     "Translate this into clear Arabic (Modern Standard, professional). Output only the translation."),
    (r"\bplain\b|\bclean\b|\bcleaner\b|\bfixed\b|نظيف", "plain",
     "Clean this up: fix spelling, grammar, spacing and broken line breaks. Keep the meaning, language and wording."),
]


def smart_paste_spec(text):
    """(instruction, kind) for 'paste as ...' requests, or None. kind: table | bullets | numbered | plain."""
    m = _PASTE.match((text or "").strip())
    if not m:
        return None
    want = (m.group(1) or m.group(2) or "").lower()
    if not want:
        return None
    for pat, kind, instr in _SHAPES:
        if re.search(pat, want, re.I):
            return instr, kind
    return (f"Rewrite this as: {want}. Output only the result.", "plain")


_FIX = re.compile(r"^\W*(?:please\s+|can you\s+)?(?:fix|correct|check)\s+(?:what i (?:just )?(?:typed|wrote)|my "
                  r"(?:typing|spelling|grammar|text|sentence|writing)|the (?:spelling|grammar|typos?)|(?:the )?typos?|"
                  r"that|this|it)\b|صحح|صلّح|صلح (?:اللي كتبته|الكلام|الإملاء)", re.I)


def is_fix(text):
    return bool(_FIX.search(text or ""))


FIX_PROMPT = ("Correct the spelling, grammar and punctuation of this text. Keep the meaning, the language(s), the tone, "
              "names and the line breaks exactly. Don't add or remove anything else. Output ONLY the corrected text.")

_OCR = re.compile(r"\b(copy|get|grab|extract|read)\s+(?:the\s+)?(?:text|words)\s+(?:from|in|off|out of)\s+"
                  r"(?:this|the|that|an?)?\s*(?:picture|image|photo|screenshot|pic|scan|screen|here|area)?\b|"
                  r"\b(ocr|text from (?:this|the|a) (?:picture|image|photo|screenshot))\b|انسخ (?:الكلام|النص) (?:من|اللي في) (?:الصورة|ده)",
                  re.I)


def is_ocr(text):
    return bool(_OCR.search(text or ""))


OCR_PROMPT = ("Copy out ALL the text in this picture exactly as written, in its original language(s). Keep the line "
              "breaks and reading order. Write tables as rows with cells separated by a TAB. Output ONLY the text - "
              "no notes, no description. If there is no text, output nothing.")


# ---------------- formatting for the rich clipboard ----------------
def _md_rows(text):
    rows = []
    for ln in text.strip().splitlines():
        ln = ln.strip()
        if not ln.startswith("|") and "|" not in ln:
            continue
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "--") for c in cells):
            continue  # the |---|---| line
        rows.append(cells)
    return rows


def to_clipboard_formats(result, kind):
    """(plain_text, html_or_None) for a smart-paste result."""
    if kind == "table":
        rows = _md_rows(result)
        if len(rows) >= 2:
            plain = "\n".join("\t".join(r) for r in rows)  # tab-separated: Excel puts it in cells
            th = "".join(f"<th style='border:1px solid #999;padding:4px 8px;background:#eef2ff'>{html.escape(c)}</th>"
                         for c in rows[0])
            trs = "".join("<tr>" + "".join(f"<td style='border:1px solid #999;padding:4px 8px'>{html.escape(c)}</td>"
                                           for c in r) + "</tr>" for r in rows[1:])
            return plain, f"<table style='border-collapse:collapse'><tr>{th}</tr>{trs}</table>"
        return result, None
    if kind in ("bullets", "numbered"):
        items = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ln).strip() for ln in result.splitlines() if ln.strip()]
        if items:
            tag = "ol" if kind == "numbered" else "ul"
            plain = "\n".join((f"{i + 1}. " if kind == "numbered" else "• ") + t for i, t in enumerate(items))
            return plain, f"<{tag}>" + "".join(f"<li>{html.escape(t)}</li>" for t in items) + f"</{tag}>"
    return result, None


def _cf_html(fragment):
    """Windows 'HTML Format' clipboard data (with its byte-offset header)."""
    head = "Version:0.9\r\nStartHTML:{0:010d}\r\nEndHTML:{1:010d}\r\nStartFragment:{2:010d}\r\nEndFragment:{3:010d}\r\n"
    pre = "<html><body><!--StartFragment-->"
    post = "<!--EndFragment--></body></html>"
    dummy = head.format(0, 0, 0, 0)
    start_html = len(dummy.encode("utf-8"))
    start_frag = start_html + len(pre.encode("utf-8"))
    end_frag = start_frag + len(fragment.encode("utf-8"))
    end_html = end_frag + len(post.encode("utf-8"))
    return (head.format(start_html, end_html, start_frag, end_frag) + pre + fragment + post).encode("utf-8")


def set_clipboard_rich(plain, html_fragment=None):
    """Put text (and optionally HTML, for real tables/lists in Word/Outlook/Excel) on the clipboard."""
    import ctypes
    from ctypes import wintypes

    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype = wintypes.HGLOBAL
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

    def put(fmt, data):
        h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        u.SetClipboardData(fmt, h)

    for _ in range(10):
        if u.OpenClipboard(None):
            break
        __import__("time").sleep(0.05)
    else:
        raise RuntimeError("the clipboard is busy")
    try:
        u.EmptyClipboard()
        put(13, (plain + "\0").encode("utf-16-le"))  # CF_UNICODETEXT
        if html_fragment:
            put(u.RegisterClipboardFormatW("HTML Format"), _cf_html(html_fragment) + b"\0")
    finally:
        u.CloseClipboard()
