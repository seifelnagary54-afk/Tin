# Tin - your AI assistant next to your mouse

Tin is an AI assistant that floats next to your mouse on Windows. Two looks (Settings → General → Look):
- **Core** - a small glowing orb that opens into a bigger circle with a simple line face when you talk to it.
- **Suit** - a sleek armoured body with the core as its head: it flies after your mouse, jumps when it
  answers, hovers while it works, and points at buttons with its arm.
It can see your screen, answer questions, point at things, and click/type for you (it asks first).

## Install (one time)

1. Unzip this folder somewhere permanent, e.g. `Documents\Tin`
   (don't run it from inside the zip, and don't move the folder afterwards).
2. Double-click **Install Tin.bat**.
   - No Python yet? It opens the download page. Install it and **tick "Add python.exe to PATH"**,
     then run *Install Tin.bat* again.
3. Tin starts and the tutorial opens.

If Windows says "Windows protected your PC", click **More info → Run anyway**.

## Pin it to the taskbar (tap to start)

The installer puts a **Tin** icon on your Desktop and in the Start menu.
- Windows 11: open Start → All apps → right-click **Tin** → **Pin to taskbar**.
- Windows 10: right-click the **Tin** icon on the Desktop → **Pin to taskbar**.

Tap the pinned icon to start Tin. If Tin is already running, tapping it opens the ask box.
(Windows doesn't let apps pin themselves, so this one click is up to you.)

## AI brain - pick one (free options first)

| Provider | Cost | What you need |
|---|---|---|
| **Google Gemini** (default) | **Free** with daily limits | Key from aistudio.google.com/apikey (starts with `AIza` or `AQ.`) |
| **Groq** | **Free** with rate limits | Key from console.groq.com/keys (starts with `gsk_`) |
| **Cloudflare Workers AI** | Free daily allowance | Account ID + Workers AI API token |
| **Offline - Ollama** | **Free, unlimited, no internet** | [Ollama](https://ollama.com/download) + `ollama pull qwen3-vl:8b` (or `qwen3-vl:2b` on laptops without a graphics card - much quicker) |
| OpenRouter | Paid (~1-3 cents/question) | Key `sk-or-...` from openrouter.ai |
| Claude (Anthropic) | Paid (~1-3 cents/question), best results | Key `sk-ant-...` from console.anthropic.com |

Notes on free plans: they have daily/minute limits - if Tin says you've hit the limit, wait a bit or switch
provider in Settings. On Gemini's free tier, Google may use what you send to improve its products, so avoid
asking Tin about confidential screens while on the free Gemini plan.

Switch any time in **Settings → AI brain**.

**Offline brain:** pick *Offline - Ollama* in Settings → AI brain and press *Check Ollama*. Nothing leaves your PC and
there are no limits. Once you've picked an Ollama model, Tin also uses it automatically whenever the online AI is
unreachable (no internet) or out of free requests - even if Gemini stays your main brain. It's fast with a graphics
card. Without one, Tin keeps it quick the heynixi way: no screenshot unless you mention the screen, a
short tool list it picks from with one word, and short replies. Voice-to-text still needs the internet; typing (Ctrl+Alt+Space) works fully offline.

## Using Tin

Tin has no main window: it's the little face by your mouse, the line/pill at the top of the screen, and
pop-ups. Click the tray icon (or say/type "settings") to open Settings. Click a long answer to read all of it.

| Do this | What happens |
|---|---|
| Hold **left Alt** | Talk; let go to send (Alt+Tab and other Alt shortcuts still work) |
| **Ctrl + Alt + Space** | A small bar next to your mouse to type a question |
| **Ctrl + Alt + Space, Space** | The command bar, with suggestions and your recent questions |
| **Ctrl + Alt + X** or **Esc** | Stop Tin right now |
| Mouse into the **top-left corner** | Emergency stop while Tin is clicking |

The talk key can be changed in Settings (left Alt, Ctrl+Alt+V, F4, F7, F8, F9, F10).

Before Tin clicks something, it flies over to that button first so you can see what it's about to press.

## Personality and voice

Settings → *Voice and personality*:
- **Professional** - calm, precise assistant.
- **Friendly** - casual and human, like a mate.
- **Roast me** - a sarcastic friend who teases you first and then actually helps (never about
  looks, identity or anything serious - and it drops the jokes when you're stressed).
- Voice: "Automatic - calm female voice" (default) or "calm male voice", or pick any installed Windows voice,
  plus the speed. For British or Irish accents, add "English (United Kingdom)" or "English (Ireland)" in
  Windows Settings → Time & language → Speech → Add voices, then choose it in Settings.

## Costs and privacy

- Each question sends a screenshot to your chosen AI provider. Usually 1-3 US cents (less on cheaper models).
- Keys are stored encrypted for your Windows user in `%APPDATA%\NixBuddy`.
- Voice-to-text uses Google's free speech service. Tin's own windows are hidden from its screenshots.

## Problems?

- Run **Start Tin (show errors).bat** to see error messages.
- Log file: `%APPDATA%\NixBuddy\nix.log` (Help tab → *Open log folder*).
- Shortcuts don't work inside apps running as Administrator unless Tin is too.

## New tricks
- **Arrange windows:** "put Chrome left and Word right", "Chrome and Excel side by side", "make this full screen", "minimise this".
- **Find files:** "find the PDF I downloaded yesterday about tenders", "open the Excel from last week on my desktop".
- **Answer length:** end with "short" / "briefly" / "باختصار" for a quick answer, or "in detail" / "step by step" / "بالتفصيل" for more.
- **Keep listening:** after answering something you said, Tin listens ~4 seconds for a follow-up (no Alt needed). Turn off in Settings > More settings.
- **Homework helper:** point at a question and say "solve this" / "help me with this question" / "حل السؤال ده" - Tin teaches it step by step on the whiteboard.
- **Quiz me:** after an explanation say "quiz me" - a small card with 3 questions.
- **Draw-along:** "teach me to draw a cat" / "draw a house slowly so I can copy" - a slow, simple drawing, one part at a time.
- **Mark things on screen (exact):** "highlight Total due", "circle the Save button", "underline tender", "point to Sign in", "ظلل الإجمالي". Tin asks Windows for the real position, so the marks sit exactly on the thing. Highlights are a see-through marker; arrows stop right at the edge of the target. When the AI draws on screen it uses the same lookup.
- **Voice typing:** hold Alt and say "type: see you at five" - typed exactly where your cursor is, no AI.
- **Flashcards:** quiz questions you get wrong are saved. Say "review my cards" - each card is done after two right answers in a row.
- **App + file:** "open Excel and the tender file", "open Chrome and the budget PDF".
- **Pen (draw on screen yourself):** Pen button on the bar at the top, the tray, or say "pen" / "let me draw on the screen". Tools: pen (P), highlighter (H), arrow (A), box (B), colours 1-5, undo (Ctrl+Z or right-click), clear (C), mouse mode (M) to click your apps while the drawings stay, Esc to close. Drag the highlighter over text and it snaps to exactly those words; elsewhere it straightens itself. Tin can see your drawings - circle something and ask "what's this?".
- **Tin draws on your screen:** "draw a smiley here", "draw a cat on my screen", "draw a moustache on this photo", "ارسم قطة على الشاشة". Tin sketches it live with a pen, right where you're looking (near the mouse unless you say where). It stays up ~45 seconds - say "clear" to remove it. If the Pen is open, Tin draws into your drawing, so you can undo it or draw over it.
- **Captions on the island:** what you said shows in quotes as soon as Tin hears it, then Tin's answer appears word by word in time with the voice.
- **Typing:** Tin types word by word again (any language, Arabic too) instead of pasting. Only very long text (over ~2500 letters) is pasted.
- **Whiteboard:** each part fills in with a quick sweep instead of appearing at once; lessons talk in the natural voice and the next part starts as soon as the sentence ends.
- **Explain this error:** when an error pops up in any app, a small "Explain this error" button appears next to it. Click it for what went wrong and how to fix it. (Settings › More settings to turn off.)
- **What am I agreeing to?** On a contract, terms page, quote or PDF, ask "what am I agreeing to?" / "should I sign this?" / "لخص العقد". Tin reads the WHOLE document (not just what's on screen) and lists the key points, money, dates, risks and questions to ask. Not legal advice.
- **Battery & Wi-Fi:** heads-ups at 20% and 10% battery, weak Wi-Fi, and offline/back online. When the battery is low Tin saves power (slower animations, mic not kept open) until you plug in.
- **Meeting countdown:** say "I have a meeting at 3" / "meeting with Ahmed at 4:30 pm" / "عندي اجتماع الساعة 3" - 5 minutes before, the bar shows "📅 Meeting with Ahmed · 4:59" and counts down. If Outlook is open, Tin also picks up your Outlook meetings (checked every 10 minutes; it never opens Outlook itself). "my meetings" lists them, "cancel my meeting reminders" clears the ones you told it.
- **Smart paste:** copy something, then say "paste as a table" / "paste as bullets" / "paste it cleaner" / "paste in English" / "paste as an email". Tables and lists paste as real tables/lists in Word, Outlook and Excel.
- **Fix what I typed:** "fix what I typed" / "fix my spelling" / "صحح اللي كتبته" corrects the highlighted text (or the line you're on) and types the fixed version over it.
- **Text from a picture:** "copy the text from this picture" - drag a box around it; the text goes on your clipboard.
- **General questions:** "what's the price of gold today?", "who won yesterday?", "how do I make koshary?" are answered straight away (no screenshot), with a Google search for anything current.
- **Opening apps Tin doesn't know:** "open X" now searches every shortcut, Store app and program folder (and understands "vs code", "acad"...). Whatever it finds, it remembers. If it can't find it, a small card asks how to open it (paste a link/path, pick the app, or search the web) - and Tin remembers your answer.
- **Tin learns (and always asks first):** it notes which app/Office file is in front every 20 s (no keystrokes, no screenshots) and offers "Good morning - open your usual?" or "You usually open Excel after Outlook - open it?"; when you correct it ("no, I meant...", "always...") it asks "Remember this for next time?"; names you keep saying (INSPERA, ADES...) → "Add to my word list?" so speech-to-text spells them right. Turn off in Settings › More settings.
- **PDFs in your style:** drop 2-3 documents YOU wrote on the bar at the top → "Learn my style from these". Then drop any PDF (form, questionnaire, audit, checklist) → "Answer it in my style" → a Word file "<name> - answered.docx" appears next to it, written the way you write. Facts it can't know are left as [brackets]. Your style guide is in %APPDATA%\NixBuddy\my_style.md (you can edit it).
- **Better drawings, fast:** the whiteboard now uses real pictures made by an image AI (illustrations, 3D-style models, sketches), with labels and arrows that Tin points at the right parts itself. "draw a cat here" / "draw a rocket on my screen" pops a cut-out picture next to your mouse ("clear" removes it). Charts, flowcharts, maths and circuits still use the precise drawing tools; simple turnable 3D shapes still work.
- **Voice:** multilingual natural voices (English + Arabic in one voice), automatic retries when the voice service hiccups, and no more "write English" mishearing.
- **Island:** opens and closes smoothly (no more window resizing every frame).
- **Languages:** Settings › "I listen in" - English by default; pick "English + Arabic" (or Arabic only, French, German...) yourself. With one language chosen, speech-to-text never guesses another one.
- **Explain button** on the bar: explains what's on your screen right now.
- **Knows your app:** in Excel you get formulas and Excel steps, in Word Word steps, in Outlook email wording, etc.
- **Faster-way tips:** lots of copy-paste or switching between two windows → a card offers a faster way (side by side, smart paste). Only Ctrl+V / Alt+Tab are counted, nothing you type.
- **Prayer countdown:** 5 minutes before each prayer the bar quietly shows "🕌 Asr · 4:59" (your city from Settings).
- **Folder tidy:** "tidy my downloads" / "clean my desktop" → sorts loose files into folders (asks first, never deletes; "undo the tidy").
- **Dictation:** "start dictation" → types what you say until "stop dictation" (or press the talk key).
- **Voice shortcuts:** "Tin, screenshot", "mute", "volume up/down", "lock my PC". **Whisper mode:** "whisper mode" / "text only" → no voice; "voice on" to undo.
- **Zoom lens:** "zoom here" → a magnifier that follows the mouse (Esc / "stop zoom"). **Colour picker:** "what colour is this?" → #hex copied.
- **Currency:** "100 dollars in pounds", "50 euro to EGP" (today's rate).
- **Usage:** "show my usage". **Themes:** Settings › Theme or "midnight theme" (navy, midnight, ocean, graphite, plum). **Personality:** "be a teacher", "be short", "be funny"…
- **Calculator:** "15% of 2,400", "350 times 12", "square root of 81" (answer copied). **Dark mode:** "dark mode on" / "light mode". **Brightness:** "brighter", "dimmer", "brightness 40".
- **Sound output:** "switch sound to headphones / speakers", "connect my headphones". **Close all but:** "close everything except Chrome" (asks first; apps still ask to save).
- **Downloads:** "open my last download", "find duplicates" (extra copies → Recycle Bin, asks first). **Speed test:** "speed test". **Startup apps:** "startup apps" → untick what you don't need.
- **Explain like I'm 10:** "explain like I'm 10" on/off. **Video summary:** "summarise this video" with a YouTube video open in Chrome/Edge.
- **New avatars:** Settings › Avatar, or say "be a ghost" / "switch to the robot" / "become a blob" / "back to classic". Blob hops and squishes, Mini robot sways its antenna and hovers on jets, Ghost floats with a wavy tail.
- **Playful Tin:** stop moving the mouse and Tin sits down; poke it with the pointer and it hops away (catch it 4 times for a celebration). Leave the mouse alone for 20 s and it wanders about.
- **Stand on an app:** "stand on Chrome", "sit on Excel" (never opens it; on the taskbar button if it isn't open), "come back". While Tin works in an app it stands on it and the app glows blue.
- **Tin plays games:** open a turn-based game (chess, tic-tac-toe, solitaire, sudoku, 2048, Wordle...) and say "play this game for me" / "play chess for me" / "العب". Tin keeps playing move after move until it's over (Esc stops it). About one move every 3-5 seconds; not for fast action games.
- **WASD / 3D games:** "play this game for me" now also walks, sprints, jumps and turns in movement games (short bursts with real game keys) - good for exploring and slow tasks, not for fights or races.
- **Voice game controls:** say "game controls on", then "forward", "run", "back", "left", "right", "jump", "turn left/right/around", "look up/down", "attack", "aim", "use", "reload", "inventory", "press F", "stop" - pressed instantly with keys games notice. "game controls off" lets go of everything. Tip: if your game uses Alt, set Tin's talk key to F8 (Settings).
