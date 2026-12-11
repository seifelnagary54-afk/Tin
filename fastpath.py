"""Instant answers that don't need the AI at all (so they take well under a second):
time / date / day, battery, prayer times, weather, timers and reminders, opening apps and sites,
music and volume, screenshots.

match(text) returns a function that does the job and returns the answer text, or None if the AI should
handle the request. Anything the least bit ambiguous goes to the AI.
"""
import datetime
import re

PRAYERS = {"fajr": "Fajr", "fajer": "Fajr", "fagr": "Fajr", "dhuhr": "Dhuhr", "zuhr": "Dhuhr", "duhr": "Dhuhr",
           "dhuhur": "Dhuhr", "asr": "Asr", "maghrib": "Maghrib", "magrib": "Maghrib", "isha": "Isha",
           "esha": "Isha", "sunrise": "Sunrise"}
NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "half an": 0.5,
             "half a": 0.5}
NOT_APP = re.compile(r"\b(file|folder|email|mail from|document|pdf|the last|my last|it|this|that|these|those|"
                     r"link|tab|settings? for|page about|picture|photo|routine|my)\b", re.I)


# Polite openings that don't change what's being asked ("could you please open notepad" = "open notepad").
POLITE = re.compile(
    r"^(?:(?:can|could|would|will)\s+(?:you|u)\b|please\b|kindly\b|would\s+you\s+mind\b|do\s+you\s+mind\b|"
    r"(?:let'?s|let\s+us)\b|go\s+ahead\s+and\b|is\s+it\s+possible\s+(?:for\s+you\s+)?to\b|"
    r"i(?:'d|\s+would)\s+like(?:\s+you)?\s+to\b|i\s+(?:want|need)(?:\s+you)?\s+to\b|"
    r"i(?:'m|\s+am)\s+hoping\s+you\s+could\b|it\s+would\s+be\s+great\s+if\s+you\s+could\b)\s*,?\s*", re.I)

# "stop", "cancel that", "never mind", "ok stop please"... - stop whatever Tin is doing, no AI needed.
STOP = re.compile(r"^\W*(?:(?:no|ok(?:ay)?|wait|actually|tin)[\s,]+)*(?:stop|cancel|never ?mind|forget (?:about )?it|"
                  r"(?:stop|cancel) (?:it|that|this))(?:[\s,]+(?:please|now|tin))*[\s.!?]*$", re.I)
# "undo", "undo that", "put it back" - reverse Tin's last action while it's fresh.
UNDO = re.compile(r"^\W*(?:(?:ok(?:ay)?|tin)[\s,]+)?(?:undo(?: (?:it|that|this))?|put it back|take (?:it|that) back)"
                  r"(?:[\s,]+please)?[\s.!?]*$", re.I)


# "go back to the first one", "show the previous drawing", "ارجع للرسمة الأولى"
BOARD_BACK = re.compile(
    r"\b(go back|back|return|bring back|bring|show|undo|switch back|put)\b.*\b(first|previous|"
    r"last|earlier|old|older|original|other)\b.*\b(one|board|drawing|draw|picture|version|sketch|rocket|tank|image)"
    r"|\b(previous|earlier|first|old|last) (board|drawing|version|sketch|picture)\b"
    r"|(ارجع|رجع|رجعلي|اعرض).*(الاول|الأول|الأولى|الاولى|القديم|القديمة|اللي قبل)", re.I)


def board_back(text):
    """None, or 'first' / 'previous' when you're asking for an earlier drawing back."""
    t = (text or "").lower()
    if not BOARD_BACK.search(t):
        return None
    return "first" if re.search(r"\bfirst\b|\boriginal\b|الاول|الأول|الأولى|الاولى", t) else "previous"


# ----- how long the answer should be: say "short" / "explain more" at the end -----
_SHORT = re.compile(r"(?:[,.]?\s*(?:in short|short(?:ly)?|briefly|be brief|quick(?:ly)?|one line|in one line|tl;?dr|"
                    r"keep it short|short answer|باختصار|بسرعة|في سطر))\s*[.!?]*$", re.I)
_LONG = re.compile(r"(?:[,.]?\s*(?:explain more|in detail|in more detail|detailed|with details|long answer|"
                   r"explain it fully|tell me more|step by step|بالتفصيل|اشرح اكتر|اشرح أكثر))\s*[.!?]*$", re.I)


def length_hint(text):
    """(text without the cue, note for the AI): '... short' -> a one-or-two sentence answer, '... in detail' -> more."""
    t = (text or "").strip()
    m = _SHORT.search(t)
    if m and m.start() > 0:
        return t[:m.start()].strip(" ,."), "\n\n(Answer very briefly: one or two short sentences.)"
    m = _LONG.search(t)
    if m and m.start() > 0:
        return (t[:m.start()].strip(" ,."),
                "\n\n(Explain in detail, step by step, with an example. Take as much room as it needs.)")
    return t, ""


# ----- homework help: "solve this", "help me with this question", "حل السؤال ده" -----
_HOMEWORK = re.compile(r"\b(homework|home work|solve this|solve it|this (question|problem|exercise|equation)|"
                       r"help me (with|solve|understand) (this|it|the question)|explain this (question|problem))\b"
                       r"|حل (السؤال|المسأل|ده|دي)|السؤال ده|المسألة|الواجب", re.I)


def homework(text):
    """Extra instructions when you ask for homework help (or None)."""
    if not _HOMEWORK.search(text or ""):
        return None
    return ("\n\n(Homework help: read the question on the screen near the mouse pointer. Teach it step by step on "
            "the whiteboard - one short step per part, each with a 'say' line - using real 3D objects for 3D "
            "geometry, labels on everything and the working written out. Explain in simple words, show HOW to get "
            "the answer, then give the final answer clearly. Use the user's language.)")


# ----- draw-along: "draw a cat slowly so I can copy", "teach me to draw a house" -----
_DRAW_ALONG = re.compile(r"\b(draw[- ]along|draw (it |this )?slow(ly)?|slowly so i can|so i can (copy|follow|draw)|"
                         r"teach me (how )?to draw|how (do i|to|can i) draw|step by step drawing)\b"
                         r"|ارسم ببطء|علمني (ارسم|أرسم)|ازاي ارسم", re.I)


def draw_along(text):
    """Extra instructions for a slow drawing you can copy on paper (or None)."""
    if not _DRAW_ALONG.search(text or ""):
        return None
    return ("\n\n(Draw-along: make a SIMPLE 2D line drawing on the whiteboard - no 3D objects, no shading, plain "
            "outlines - that someone can copy on paper. Build it in order: big shapes first, then smaller parts, then "
            "details, 8-14 parts. Give EVERY part a short 'say' line telling the user what to draw now, e.g. "
            "'Now draw a big oval for the body'.)")


_QUIZ = re.compile(r"^\W*(?:ok(?:ay)?[,\s]+)?(?:quiz me|test me|give me a quiz|ask me (?:some |a few )?questions|"
                   r"check if i understood|اختبرني|امتحني|اسألني)\b", re.I)


_CARDS = re.compile(r"^\W*(?:ok(?:ay)?[,\s]+)?(?:review|study|practi[cs]e|go over|show)\s+(?:my\s+)?(?:flash\s?cards|cards|"
                    r"mistakes|wrong answers)\b|^\W*flash\s?cards\W*$|راجع(?:لي)? (?:الكروت|اخطائي|أخطائي)", re.I)


def is_cards(text):
    return bool(_CARDS.search(text or ""))


_PEN = re.compile(r"^\W*(?:ok(?:ay)?[,\s]+)?(?:open\s+|start\s+|give me\s+(?:the\s+|a\s+)?)?(?:the\s+)?(?:pen|pen mode|"
                  r"pen tool|marker|highlighter pen|annotate|annotation mode|annotate (?:the |my )?screen|"
                  r"draw on (?:the |my )?screen|let me (?:draw|annotate|write|highlight)(?: on (?:the |my )?screen)?|"
                  r"قلم|القلم|ارسم على الشاشة|خليني ارسم)\W*$", re.I)


_ON_SCREEN = re.compile(r"\b(draw|sketch|doodle|paint)\b.*\b(on (my |the |this )?screen|here|on this|over (this|it|that)|"
                        r"on top of|next to (this|it|my mouse|the mouse)|where my mouse is|on (the |this )?(photo|picture|page|image))\b"
                        r"|ارسم .*(على الشاشة|هنا)", re.I)


def screen_drawing(text):
    """Extra instructions when you ask Tin to draw a picture right on the screen (or None)."""
    if not _ON_SCREEN.search(text or ""):
        return None
    return ("\n\n(Draw it directly ON THE SCREEN with the 'draw' tool, one 'sketch' shape - not the whiteboard. "
            "Put it where asked (near the mouse if nowhere else is said) and keep it clear of important things. "
            "Make it a clean, recognisable line drawing: 8-30 strokes, big simple shapes first, then details; "
            "curves need enough points to look round (a circle = 16+ points, closed). Use 'fill' on closed shapes "
            "for colour (e.g. a gold sun, a red heart), dark lines for outlines. Say one short line about it.)")


# ----- "what am I agreeing to?": the key points of a contract / terms / agreement on screen -----
_AGREE = re.compile(r"\b(what am i (agreeing|signing)|should i (sign|accept|agree)|before i (sign|accept|agree)|"
                    r"(read|check|explain|summari[sz]e) (this|the) (contract|agreement|terms|t&cs?|policy|offer|"
                    r"lease|quotation|quote|nda|invoice|purchase order|po)|what('s| is) (the )?(catch|fine print)|"
                    r"terms and conditions|anything (bad|risky|hidden) (in|about) (this|it))\b|"
                    r"(اقرا|اقرأ|لخص) (العقد|الاتفاقية|الشروط)|(قبل ما|هل) (امضي|أمضي|اوقع|أوقع)", re.I)


def is_agreement(text):
    return bool(_AGREE.search(text or ""))


AGREE_PROMPT = (
    "Read this document like a careful reviewer for the user before they sign or accept it. Give:\n"
    "1) What it is, in one line.\n2) The key points they're agreeing to (short bullets).\n"
    "3) Money: every amount, fee, penalty, payment term, price change.\n"
    "4) Dates: start, end, deadlines, notice periods, auto-renewal.\n"
    "5) Watch out: anything unusual, one-sided, risky or hidden (liability, termination, data use, exclusivity, "
    "jurisdiction).\n6) Questions worth asking before signing.\n"
    "Be concrete and quote the clause numbers. Note at the end that this isn't legal advice. Use the user's "
    "language.")


def is_pen(text):
    return bool(_PEN.search(text or ""))


def is_quiz(text):
    return bool(_QUIZ.search(text or ""))


# ----- mark things on screen, exactly: "highlight Total due", "circle the Save button", "point to Sign in" -----
_MARK = re.compile(r"^\W*(?:please\s+|can you\s+|could you\s+)?(highlight|hi ?light|high ?light|i light|"
                   r"hilight|circle|underline|box|put a box around|"
                   r"mark|point (?:at|to)|arrow (?:at|to)|show me where|ظلل|علم على|علّم على|حدد|وريني فين)\s+(?!back\b)"
                   r"(?:the\s+|a\s+|an\s+)?(?:word\s+|words\s+|text\s+)?(.+?)"
                   r"(?:\s+(?:button|link|tab|word|words|text|option|icon|menu|field|box))?"
                   r"(?:\s+(?:on|in) (?:the |this |my )?(?:page|screen|window|document))?(?:\s+is)?\s*[.!?]*$", re.I)
_MARK_KIND = {"highlight": "highlight", "ظلل": "highlight", "حدد": "highlight", "circle": "circle", "underline": "underline",
              "box": "box", "put a box around": "box", "mark": "circle", "علم على": "circle", "علّم على": "circle"}
_VAGUE = re.compile(r"^(it|this|that|these|those|here|there|everything|all|error|errors|mistake|mistakes|problem|"
                    r"important (part|bits?|stuff)|key (points?|parts?)|answer|main (idea|point)|ده|دي|دا)$", re.I)


def mark_target(text):
    """(shape type, exact text to find) for 'highlight X' style requests, or None (vague ones go to the AI)."""
    m = _MARK.match((text or "").strip())
    if not m:
        return None
    verb, target = m.group(1).lower(), m.group(2).strip(" \"'“”‘’")
    if re.fullmatch(r"(?:hi ?light|high ?light|i light|hilight)", verb):
        verb = "highlight"  # (the speech-to-text often mishears "highlight")
    # "the text that says Also fixed" / "the part where it says ..." -> just the words
    q = re.match(r"^(?:text|part|line|bit|sentence|words?|button|link|thing|one)?\s*(?:that says|which says|saying|"
                 r"where it says|that reads|called|named|labell?ed)\s+(.+)$", target, re.I)
    if q:
        target = q.group(1).strip(" \"'“”‘’")
    if not target or len(target) > 60 or _VAGUE.match(target):
        return None
    return _MARK_KIND.get(verb, "arrow"), target


def mark_job(text, app):
    spec = mark_target(text)
    if not spec:
        return None
    kind, target = spec

    def job():
        import screenfind
        import winutil

        try:
            hint = winutil.cursor_pos()
        except Exception:  # noqa: BLE001
            hint = None
        res = screenfind.find(target, hint, words=kind in ("highlight", "underline"))
        if not res:
            raise LookupError(target)  # not found by name: the AI looks at the screen instead
        rect = screenfind.union(res["rects"])
        shape = {"type": kind, "target": target, "rect": rect, "rects": res["rects"],
                 "x": (rect[0] + rect[2]) // 2, "y": (rect[1] + rect[3]) // 2, "auto_start": kind == "arrow",
                 "color": "yellow" if kind == "highlight" else "cyan"}
        app.q.put(("draw", [shape]))
        return "There it is." if res["how"] != "near" else f"That's the closest match for \"{target}\"."
    return job


# ----- voice typing: "type: see you at five" types exactly that where your cursor is (no AI) -----
_DICTATE = re.compile(r"^\W*(?:type|dictate|write down|اكتب)\s*(?:this|exactly|out)?\s*[:,\-]?\s+(.+)$", re.I | re.S)
_TARGETED = re.compile(r"\b(in|into|on) (the|this|that|my) [\w ]{0,20}(box|field|bar|search|chat|tab|window|app)\b|"
                       r"^(an? |some )(email|message|essay|letter|reply|paragraph|summary|story|poem|post)\b", re.I)


def dictation(text):
    """What to type, word for word, or None ('type an email to Ali' and 'type hi in the search box' go to the AI)."""
    m = _DICTATE.match(text or "")
    if not m or _TARGETED.search(m.group(1)):
        return None
    words = m.group(1).strip()
    return words or None


def is_stop(text):
    return bool(STOP.match(text or ""))


def is_undo(text):
    return bool(UNDO.match(text or ""))


SITES = {
    "youtube": "https://youtube.com", "google": "https://google.com", "gmail": "https://mail.google.com",
    "whatsapp": "https://web.whatsapp.com", "facebook": "https://facebook.com", "instagram": "https://instagram.com",
    "chatgpt": "https://chatgpt.com", "linkedin": "https://linkedin.com", "netflix": "https://netflix.com",
    "tiktok": "https://tiktok.com", "twitter": "https://x.com", "reddit": "https://reddit.com",
    "amazon": "https://amazon.eg", "spotify": "https://open.spotify.com", "github": "https://github.com",
    "google maps": "https://maps.google.com", "google translate": "https://translate.google.com",
    "wikipedia": "https://wikipedia.org", "pinterest": "https://pinterest.com", "twitch": "https://twitch.tv",
    "يوتيوب": "https://youtube.com", "فيسبوك": "https://facebook.com", "فيس بوك": "https://facebook.com",
    "انستجرام": "https://instagram.com", "انستغرام": "https://instagram.com", "انستا": "https://instagram.com",
    "جوجل": "https://google.com", "تيك توك": "https://tiktok.com", "واتساب": "https://web.whatsapp.com",
}
OPEN_WORD = re.compile(r"^(open|launch|start|go to|pull up|bring up|افتح|افتحلي|شغل|شغلي)\b", re.I)


def _many_sites(t):
    """[(name, url)] for two or more known websites in an 'open ...' request, in the order you said them."""
    if not OPEN_WORD.search(t):
        return None
    text = re.sub(r"\bgoogle chrome\b|\bchrome\b|\bbrowser\b|\bnew tabs?\b", " ", t)
    hits = []
    taken = []
    for name in sorted(SITES, key=len, reverse=True):  # "google maps" before "google"
        for mm in re.finditer(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text):
            if any(a <= mm.start() < b for a, b in taken):
                continue
            taken.append((mm.start(), mm.end()))
            hits.append((mm.start(), name, SITES[name]))
    for mm in re.finditer(r"\b[\w-]+\.(?:com|net|org|io|ai|eg|tv)\b", text):
        hits.append((mm.start(), mm.group(), "https://" + mm.group()))
    hits.sort()
    out, seen = [], set()
    for _pos, name, url in hits:
        if url not in seen:
            seen.add(url)
            out.append((name, url))
    return out if len(out) >= 2 else None


def _clean(t):
    t = t.strip().lower()
    t = re.sub(r"^(hey |ok |okay )?tin[, ]+", "", t)
    for _ in range(3):  # "please could you ..." has more than one
        t2 = POLITE.sub("", t, count=1)
        if t2 == t:
            break
        t = t2
    return t.strip(" ?.!,")


def _amount(num, unit):
    n = NUM_WORDS.get(num, None)
    if n is None:
        try:
            n = float(num)
        except ValueError:
            return None
    unit = unit.lower()
    if unit.startswith(("hour", "hr")):
        return n * 60
    if unit.startswith(("sec", "s")):
        return n / 60
    return n


def _perch_job(pj, app):
    kind, name = pj

    def job():
        import perch

        if kind == "back":
            app.q.put(("call", app.unperch))
            return "Coming back."
        got = perch.find_window(name)
        if got:
            h, label = got
            app.q.put(("call", lambda: app.perch_on(hwnd=h)))
            return f"Standing on {label}."
        r = perch.taskbar_button(name)
        if r:
            app.q.put(("call", lambda: app.perch_on(rect=r)))
            return f"{name.title()} isn't open, so I'm standing on its taskbar button."
        return f"I can't see {name} open or on the taskbar."
    return job


def match(text, app):
    t = _clean(text)
    if not t or len(t) > 90:
        return None

    # ----- currency: "100 dollars in pounds" (today's rate)
    try:
        import more

        job = more.currency_job(text)
        if job:
            return job
    except Exception:  # noqa: BLE001
        pass

    # ----- highlight / circle / point to something on screen (exact position from Windows)
    job = mark_job(text, app)
    if job:
        return job

    # ----- open an app AND a file: "open Chrome and the tender PDF", "open Excel and the budget file"
    m = re.match(r"^(?:please\s+|can you\s+)?(?:open|launch|start|افتح)\s+(.+?)\s+(?:and|و)\s+(?:also\s+)?(.+)$",
                 text.strip().rstrip(".!?"), re.I)
    if m:
        try:
            import files_quick

            name, rest = m.group(1).strip(), m.group(2).strip()
            if name.lower().split()[-1] not in files_quick.TYPES:  # (Excel/Word/PDF: opening the file opens the app)
                fjob = files_quick.parse("open " + rest)
                ajob = match("open " + name, app) if fjob else None
                if fjob and ajob:
                    def both(ajob=ajob, fjob=fjob):
                        a = ajob()
                        a = a.get("text", "") if isinstance(a, dict) else (a or "")
                        return (a.rstrip(".") + ". " if a else "") + fjob()
                    return both
        except Exception:  # noqa: BLE001
            pass

    # ----- "restart Tin" / "quit Tin"
    if re.fullmatch(r"(?:please )?(?:restart|reload|reboot)(?: tin| yourself| the app)?", t):
        def restart():
            app.q.put(("call", app.restart))
            return "Restarting - back in a few seconds."
        return restart
    if re.fullmatch(r"(?:(?:show|open|start|run)(?: me)? (?:the )?)?(?:tutorial|tour|guide)|how (?:do i|to) use (?:you|tin)"
                    r"|(?:show me )?(?:the |your )?controls|how do you work", t.strip(" ?!.")):
        def tut():
            app.q.put(("call", app.open_tutorial))
            return "Opening the tutorial."
        return tut
    # ----- "close the tabs you opened", "close everything you opened", "close them" (after Tin opened sites)
    if re.fullmatch(r"(?:i said |just |please |can you |now |only |ok |okay )*(?:close|shut|get rid of|اقفل|قفل)\s+(?:(?:all|both|"
                    r"the|of|those|these|every)\s+)*(?:tabs?|sites?|websites?|pages?|things?|stuff|everything|them|"
                    r"what|apps?|programs?|windows?|tabs and apps|apps and tabs|اللي)?\s*(?:that\s+|which\s+)?(?:you(?:'ve| have)?|u)\s+(?:just\s+)?(?:opened|open|"
                    r"started)(?:\s+(?:earlier|before|today|for me|just now))?|(?:i said |please |now )?close (?:all |both |"
                    r"the |those |these |of )*(?:them|those|both|them all|all of them|two|three|four|five|\d+)"
                    r"(?: of them| tabs?| apps?)?", t.strip(" .!?")):
        said = t
        want_tabs = not re.search(r"\b(apps?|programs?|windows?)\b", said) or re.search(r"\b(tabs?|sites?|pages?)\b", said)
        want_apps = bool(re.search(r"\b(apps?|programs?|windows?|everything|stuff|things?)\b", said))

        def close_opened():
            import actions
            import screenfind

            import collections

            now = __import__("time").time()
            counts = collections.Counter(w for tt, w in actions.OPENED_SITES if now - tt < 90 * 60) if want_tabs \
                else collections.Counter()
            words = list(counts)
            has_apps = bool(actions.OPENED_WINDOWS) and want_apps
            if not words and not has_apps:
                return ("I haven't opened any " + ("apps" if want_apps and not want_tabs else "tabs") +
                        " since I started, so I left everything as it is. Tell me which one to close.")
            closed = []
            for w in words:
                closed += screenfind.close_tabs(w, most=counts[w])  # only as many as I opened (newest first)
            if want_tabs:
                actions.OPENED_SITES.clear()
            apps = actions.close_opened_windows() if want_apps else []
            bits = []
            if closed:
                bits.append(f"{len(closed)} tab{'s' if len(closed) != 1 else ''}")
            if apps:
                bits.append(", ".join(a.title() for a in apps[:4]))
            if not bits:
                return "Those are already closed."
            return "Closed " + " and ".join(bits) + "."
        return close_opened

    # ----- "close both youtube tabs", "close youtube", "close all the gmail tabs" -> straight from the tab list
    m = re.fullmatch(r"(?:i said |just |please |can you |now )*(?:close|shut|kill|get rid of|اقفل|قفل)\s+(?:(?:all|both|the|my|every|those|these|"
                     r"of|two|three|\d+|كل)\s+)*(.+?)(?:\s+(?:tabs?|windows?|pages?|تابات?))?(?:\s+(?:tabs?|in chrome|"
                     r"in edge|in the browser))?", t.strip(" .!?"))
    if m and m.group(1) and m.group(1) not in ("tin", "yourself", "it", "this", "that", "them", "everything",
                                               "the window", "window", "tab", "this tab"):
        what = m.group(1).strip()

        def close_job(what=what):
            import screenfind

            closed = screenfind.close_tabs(what)
            if not closed:
                raise LookupError("no such tab")  # (not a browser tab: the AI closes the app/window instead)
            n = len(closed)
            return f"Closed {n} {what.title() if len(what) > 3 else what} tab{'s' if n != 1 else ''}."
        return close_job
    if re.fullmatch(r"(?:please )?close (?:this|the|my|current|that) tab", t.strip(" .!?")):
        def close_this():
            import screenfind
            import winutil

            if not screenfind.browser_windows():
                raise LookupError("no browser")
            winutil.focus_window(screenfind.browser_windows()[0])
            import time as _t

            _t.sleep(0.15)
            import actions

            actions.press_keys(["ctrl", "w"])
            return "Closed it."
        return close_this
    if re.fullmatch(r"(?:please )?(?:quit|exit|close)(?: tin| yourself)", t):
        def bye():
            app.q.put(("call", lambda: app.root.after(1200, app.quit)))
            return "Bye for now."
        return bye

    # ----- "be a ghost", "switch to the robot", "change your avatar to blob"
    m = re.match(r"^\W*(?:tin[, ]+)?(?:be|become|turn into|switch to|change (?:your )?(?:avatar|look|skin) to|"
                 r"(?:use|try) the)\s+(?:a |an |the )?(blob|jelly|slime|robot|mini robot|bot|ghost|classic|normal|"
                 r"orb|tin)(?:\s+(?:avatar|look|skin|one))?\s*[.!?]*$", text.strip(), re.I)
    if m:
        want = m.group(1).lower()
        skin = ("blob" if want in ("blob", "jelly", "slime") else "robot" if "bot" in want else
                "ghost" if want == "ghost" else "core")

        def skin_job(skin=skin):
            app.settings["skin"] = skin
            app.settings.save()
            app.q.put(("call", lambda: app.buddy.set_skin(skin)))
            return {"core": "Back to my classic look.", "blob": "Blob mode! Squish.",
                    "robot": "Robot mode activated.", "ghost": "Boo! Ghost mode."}[skin]
        return skin_job

    # ----- "stand on Chrome" / "sit on Excel" / "come back": Tin flies over and stands on it (never opens it)
    try:
        import perch

        pj = perch.parse(text)
    except Exception:  # noqa: BLE001
        pj = None
    if pj:
        return _perch_job(pj, app)

    # ----- arrange windows ("put Chrome left and Word right") and find files ("the PDF I downloaded yesterday")
    for mod in ("winsnap", "files_quick"):
        try:
            job = __import__(mod).parse(text)
        except Exception:  # noqa: BLE001
            job = None
        if job:
            return job

    # ----- time / date
    if re.fullmatch(r"(what('s| is) the time|what time is it( now)?|time( now)?|tell me the time|"
                    r"what('s| is) the time now)", t):
        return lambda: datetime.datetime.now().strftime("It's %I:%M %p.").replace(" 0", " ")
    if re.fullmatch(r"(what('s| is) (the )?(date|day)( today)?|what day is (it|today)|today'?s date|"
                    r"what('s| is) today'?s date)", t):
        return lambda: datetime.datetime.now().strftime("Today is %A, %d %B %Y.")

    # ----- battery
    if re.fullmatch(r"(what('s| is) my )?battery( level| percentage| status)?( now)?|how much battery( do i have)?( left)?", t):
        import tools_extra

        return lambda: tools_extra.system_info().split(". ")[1] + "." if ". " in tools_extra.system_info() else \
            tools_extra.system_info()

    # ----- prayer times
    words = set(re.findall(r"[a-z]+", t))
    asked = [PRAYERS[w] for w in words if w in PRAYERS]
    if asked or re.search(r"\b(prayer|prayers|salah|salat|salaat|athan|adhan|azan)\b", t):
        if len(t.split()) <= 9:
            def prayer():
                import tools_more

                full = tools_more.prayer_times(app.settings["city"], app.settings["country"])
                times = re.findall(r"(Fajr|Sunrise|Dhuhr|Asr|Maghrib|Isha) (\d\d:\d\d)", full)
                if not times:
                    return full

                def ampm(hhmm):
                    h, mi = map(int, hhmm.split(":"))
                    return datetime.time(h, mi).strftime("%I:%M %p").lstrip("0")

                lines = [f"{n}   {ampm(t)}" for n, t in times]
                nxt = re.search(r"Next: (\w+)(?: \(tomorrow\))? at (\d\d:\d\d)", full)
                hot = asked[0] if asked else (nxt.group(1) if nxt else None)
                card = ("\uE708", f"Prayer times · {app.settings['city']}", lines, 15, hot)
                if asked:
                    t = dict(times).get(asked[0])
                    text = f"{asked[0]} in {app.settings['city']} is at {ampm(t)} today." if t else full
                elif nxt:
                    text = f"The next prayer is {nxt.group(1)} at {ampm(nxt.group(2))}."
                else:
                    text = "Here are today's prayer times."
                return {"text": text, "card": card}

            return prayer

    # ----- weather
    if re.fullmatch(r"(what('s| is) the )?(weather|temperature|forecast)( like)?( today| now| tomorrow)?( in [a-z .'-]+)?|"
                    r"(is it|will it) (be )?(hot|cold|rain(ing|y)?|sunny)( today| tomorrow| outside)?( in [a-z .'-]+)?|"
                    r"how (hot|cold) is it( today| outside)?( in [a-z .'-]+)?", t):
        cm = re.search(r"\bin ([a-z .'-]+)$", t)
        city = (cm.group(1) if cm else app.settings["city"]).strip().title()

        def wx():
            import tools_more

            full = tools_more.weather(city)
            parts = [p.strip() for p in full.split(". ") if p.strip()]
            if len(parts) < 2:
                return full
            head = parts[0].split(": now ", 1)
            title = f"Weather · {head[0]}" if len(head) == 2 else "Weather"
            lines = [("Now " + head[1]) if len(head) == 2 else parts[0]] + parts[1:]
            return {"text": parts[0].replace(": now", " is").rstrip(".") + ".",
                    "card": ("\uE706", title, [ln.rstrip(".") for ln in lines], 15, "Now")}

        return wx

    # ----- timers / reminders
    m = re.fullmatch(r"(set (a |an )?)?(timer|alarm)( for)? ([\w.]+|half an|half a) (seconds?|secs?|minutes?|mins?|"
                     r"hours?|hrs?)( timer)?", t) or \
        re.fullmatch(r"(set (a |an )?)?([\w.]+|half an|half a)[ -](seconds?|secs?|minutes?|mins?|hours?|hrs?)[ -]timer", t)
    if m:
        groups = [g for g in m.groups() if g]
        num_unit = re.search(r"([\w.]+|half an|half a)[ -](seconds?|secs?|minutes?|mins?|hours?|hrs?)", t)
        mins = _amount(num_unit.group(1), num_unit.group(2)) if num_unit else None
        if mins is not None and mins * 60 < 5:
            return None  # a sub-5-second timer is almost always a mishearing - let the AI ask
        if mins and groups:
            def timer():
                app.add_timer(mins * 60, "Time's up")
                due = (datetime.datetime.now() + datetime.timedelta(minutes=mins)).strftime("%I:%M %p").lstrip("0")
                length = f"{mins:g} minute{'s' if mins != 1 else ''}" if mins >= 1 else f"{mins * 60:g} seconds"
                return {"text": f"Timer set - I'll tell you at {due}.",
                        "card": ("\uE916", "Timer", [f"{length}", f"Rings at {due}",
                                                      "Cancel it from the island at the top"], 8, None)}

            return timer
    m = re.fullmatch(r"remind me (in|after) ([\w.]+|half an|half a) (seconds?|secs?|minutes?|mins?|hours?|hrs?)"
                     r"( to| that| about)? (.+)", t)
    if m:
        mins = _amount(m.group(2), m.group(3))
        what = m.group(5).strip()
        if mins:
            def remind():
                app.add_timer(mins * 60, what)
                due = (datetime.datetime.now() + datetime.timedelta(minutes=mins)).strftime("%I:%M %p").lstrip("0")
                return {"text": f"Okay - at {due} I'll remind you to {what}.",
                        "card": ("\uE823", "Reminder", [what[:1].upper() + what[1:], f"At {due}"], 8, None)}

            return remind

    # ----- music / volume
    media = [(r"(pause|play|resume)( the)?( music| song| video)?|(stop|start) the music", "play_pause", "Done."),
             (r"(next|skip)( the)?( song| track| video)?|skip this( song)?", "next", "Next one."),
             (r"(previous|last|go back a)( song| track)?|play the previous( song| track)?", "previous", "Going back."),
             (r"(turn )?(the )?volume up|louder|turn it up", "volume_up", "Louder."),
             (r"(turn )?(the )?volume down|quieter|lower the volume|turn it down", "volume_down", "Quieter."),
             (r"mute|unmute|mute (the )?(sound|volume)", "mute", "Done.")]
    for pat, act, reply in media:
        if re.fullmatch(pat, t):
            def med(act=act, reply=reply):
                import tools_extra

                tools_extra.media(act, 5)
                return reply

            return med

    # ----- pin a note
    m = re.fullmatch(r"pin( a note| this note| note)?[: ]+(.{2,200})", t)
    if m and m.group(2).strip() not in ("this", "that", "it"):
        note = text.strip()
        note = re.sub(r"^(?i:(hey |ok )?tin[, ]+)?(?i:please |can you )?(?i:pin)( a note| this note| note)?[: ]+", "",
                      note).strip(" .")

        def do_pin():
            app.q.put(("call", lambda: app.pin(note)))
            return "Pinned."

        return do_pin

    # ----- screenshot
    if re.fullmatch(r"(take|save|grab) (a )?screenshot( of (my|the) screen)?|screenshot", t):
        def shot():
            import tools_extra

            return tools_extra.save_screenshot().replace("Saved to", "Screenshot saved to")

        return shot

    # ----- open several websites at once: "open YouTube, Instagram and Facebook", "open 3 tabs on ..."
    many = _many_sites(t)
    if many:
        def open_many(urls=many):
            import time as _t
            import webbrowser

            import actions

            for i, (_name, url) in enumerate(urls):
                (webbrowser.open if i == 0 else webbrowser.open_new_tab)(url)
                actions.remember_opened(url)  # (so "close the tabs you opened" knows them)
                _t.sleep(0.35)
            names = [n.title() if n.isascii() else n for n, _u in urls]
            return "Opening " + ", ".join(names[:-1]) + " and " + names[-1] + "."
        return open_many

    # ----- open an app or a website
    m = re.fullmatch(r"(open|launch|start|run|go to)( up)? (the )?(app )?([\w .+&'-]{2,40}?)( app| application)?", t)
    if m and not NOT_APP.search(m.group(5)) and len(m.group(5).split()) <= 4:
        target = m.group(5).strip()
        sites = {"youtube": "https://youtube.com", "google": "https://google.com", "gmail": "https://mail.google.com",
                 "whatsapp web": "https://web.whatsapp.com", "facebook": "https://facebook.com",
                 "instagram": "https://instagram.com", "chatgpt": "https://chatgpt.com", "linkedin": "https://linkedin.com",
                 "netflix": "https://netflix.com", "tiktok": "https://tiktok.com", "x": "https://x.com",
                 "twitter": "https://x.com", "maps": "https://maps.google.com", "google maps": "https://maps.google.com",
                 "translate": "https://translate.google.com", "google translate": "https://translate.google.com"}
        if re.fullmatch(r"[\w-]+\.(com|net|org|io|ai|eg|co|gov|edu)(\.[a-z]{2})?(/\S*)?", target):
            goto = "https://" + target
        else:
            goto = sites.get(target)

        def do_open():
            import actions

            if goto:
                actions.open_target(goto)
                return f"Opening {target.title() if '.' not in target else target}."
            import applearn

            k = applearn._key(target)
            if k in applearn.learned():  # you taught Tin this one
                ok, msg = applearn.open_app(target)
                if ok:
                    return msg
            note = actions.open_target(target, fallback=False)
            if not note.startswith("NOT_FOUND"):
                return f"Opening {target.title()}."
            ok, msg = applearn.open_app(target)  # a wider search: every shortcut, Store apps, Program Files
            if ok:
                return msg
            app.q.put(("call", lambda: applearn.ask_how(app, target)))
            return f"I couldn't find {target} on this PC yet - show me how once and I'll remember it."

        return do_open
    return None
