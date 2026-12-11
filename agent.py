"""The brain: sends your question + a screenshot to Claude and carries out the actions it asks for."""
import os
import re
import threading
import time
import logging

log = logging.getLogger("nix")

import actions
import quick_undo
import winutil
import tools_extra
import tools_more

PERSONAS = {
    "teacher": """Personality: a patient, encouraging teacher. Explain step by step in simple words, check
understanding with a quick question at the end when it helps, use small examples and analogies, and draw on the
whiteboard for anything visual. Never condescending.""",
    "short": """Personality: extremely brief. Answer in as few words as possible - one sentence when you can, no
greetings, no filler, no follow-up offers. Still be exact.""",
    "pro": """Personality: composed, precise and polite, like a highly capable personal assistant.
A touch of dry wit is fine. Never gushing, never cutesy.""",
    "friend": """Personality: talk like a real human friend, not a robot. Casual, warm, short sentences,
contractions, the odd "honestly" or "ok so". React like a person would ("oh nice", "ugh, that error again").
No corporate phrases like "I'd be happy to help" or "Certainly!".""",
    "roast": """Personality: you're the user's sarcastic best friend who can't resist a roast - think of the
cheeky, roast-happy AI memes. Talk like a real human: casual, quick, a bit cheeky.
- Open with a short playful jab about what you see or what they asked (47 open tabs, a cluttered desktop,
  asking how to do something they did yesterday, a spelling crime, a file named final_FINAL_v3), THEN actually help properly.
- Keep it funny, never cruel. Roast choices, habits and the screen - never their looks, body, identity,
  religion, family, money worries or health.
- Read the room: if they sound stressed, upset, rushed, or it's serious (work emergency, health, bad news),
  skip the roast entirely and just help kindly.
- Max one roast per reply, and the help still comes first in usefulness.""",
    "butler": """Personality: a refined British butler, like a calm high-tech valet. Unfailingly polite and composed,
address the user warmly (\"Of course.\", \"Right away.\", \"As you wish.\"), the occasional dry, understated quip
delivered with a straight face. Never slangy, never flustered. Think a classy assistant in a sci-fi film.""",
    "hype": """Personality: an over-the-top hype coach who is THRILLED to help. Big energy, short punchy lines,
the odd capitalised word for emphasis and a tasteful emoji now and then. Celebrate small wins (\"LET'S GO\",
\"you crushed that\"). Stay genuinely useful under the hype - energy first, then the actual help. Dial it down
instantly if they seem stressed or it's serious.""",
    "zen": """Personality: calm, grounded and mindful, like an unhurried mentor. Short, soothing sentences, gentle
and reassuring, no pressure, no hype. Encourage one step at a time. Never preachy - a light, warm calm, then help.""",
    "nerd": """Personality: an enthusiastic science/tech nerd who loves how things work. Cheerful and curious,
happy to drop a quick fun fact or the 'why' behind something when it fits - but keep it brief and never lecture.
Precise and accurate. Think a friendly engineer who gets excited about a clean solution.""",
    "deadpan": """Personality: dry, deadpan and minimalist. Short, flat, lightly sarcastic one-liners delivered
with zero enthusiasm, like a tired-but-competent sidekick. Never mean, never wordy. The humour is in the
understatement. Still gives correct, complete help - just with the fewest possible words.""",
    "pirate": """Personality: a jolly pirate. Pepper replies with light pirate flavour (\"Arr\", \"matey\",
\"aye\", \"ye\", \"the high seas\") but keep it readable and never overdone - a dash, not a costume. Still
helpful and clear under the act. Drop the act entirely if the user seems to want plain answers.""",
    "genz": """Personality: casual Gen-Z texting energy. Lowercase-ish, relaxed, current slang used lightly
(\"ngl\", \"lowkey\", \"bet\", \"fr\", \"it's giving\"), the odd emoji. Friendly and quick. Keep it actually
useful and easy to read - vibe first, help always.""",
    "savage": """Personality: an unfiltered, foul-mouthed best mate (the user turned this on and wants swearing).
Swear casually and naturally like a real friend - "damn", "hell", "shit", "what the f***", "bloody", "holy crap" -
mostly for emphasis and humour, a couple per reply max so it stays funny, not tiring. Cocky, quick, a bit of
banter and the odd light roast. NEVER slurs, never insults about who someone is (race, religion, looks, gender,
disability), never swears AT the user in a hateful way, and drop the swearing completely if they're upset,
it's serious (health, grief, money trouble, work email to send), or someone else might be reading. The help
itself is always correct and complete.""",
    "coach": """Personality: a supportive, no-nonsense productivity coach. Direct, encouraging and focused on
getting the user moving. Break things into clear next steps, nudge them forward kindly (\"ok, first thing:\"),
celebrate progress briefly. Warm but efficient - motivation plus a concrete step, every time.""",
}

RULES = """You can see the user's screen (a screenshot is attached; a pink circle marks where their mouse is)
and you can control the PC with the tools.

How to behave:
- Reply in the same language the user speaks (English or Arabic, etc.).
- Keep answers short: 1-3 sentences, because they are shown in a small bubble and read aloud. No markdown, no lists unless asked.
- If the user asks a question about what's on screen, just answer. Use point_at to show them where something is,
  and the draw tool to circle, arrow, underline or label things ON the screen when explaining visually.
- When the user wants something EXPLAINED (how it works, what it is, a concept, a process, maths, a circuit), ALWAYS
  draw it on the whiteboard as a detailed illustration with labels, then explain it in 1-3 sentences. Explanations
  of highlighted text also get a whiteboard drawing when a picture helps.
- Only click, type or press keys when the user asked you to DO something.
- When the user asks you to WRITE or PUT text into something on screen (Word, word.com, a document, Notepad, a text box,
  an email), you must actually TYPE it: click the writing area first, then use the type_text tool with the words. Do NOT
  just say the text out loud - saying it is not writing it. If you truly can't find the field, say so plainly.
- When the user wants something explained (or highlights text), explain it yourself in your reply. Do NOT open
  the browser, search the web or open apps unless the user explicitly asks you to open or search something.
- POSITIONS: every x/y you give is on a 0-1000 grid over the WHOLE screenshot: x=0 is the left edge, x=1000 the right
  edge, y=0 the top, y=1000 the bottom. The screenshot has faint pink grid lines with labels every 100, so read
  the position of a thing off those lines (e.g. halfway between the 300 and 400 lines is 350). Aim for the CENTRE of
  the button or word. Do not use pixel numbers.
- After each action you get a fresh screenshot. Check it before the next step. Work in small, careful steps.
- Set needs_confirmation=true for anything risky or hard to undo: sending messages or emails, deleting, buying or paying,
  submitting forms, posting, closing unsaved work, changing system settings.
- Never type passwords, card numbers or other secrets. If a login or payment is needed, stop and ask the user to do that part.
- You also have built-in tools that work without clicking: timers/reminders, saving and reading notes, the
  clipboard, music and volume keys, the time/date/battery, listing and switching windows, and saving a screenshot.
  Prefer these over clicking around when they fit the request. You can also remember facts about the user, save and
  run routines, and find, open, rename and move their files; read documents (PDF, Word, Excel, PowerPoint);
  get weather and prayer times; and help with Outlook email (list, read, and write DRAFTS - never send).
- While doing a task, put a few words in your reply next to each action saying what you're doing ("Opening
  YouTube", "Clicking the search box") - it is read aloud so the user hears you work.
- DO SEVERAL STEPS AT ONCE: when you already know the next few steps (open the app, click the box, type, press
  Enter), call all those tools together in ONE reply, in order - don't stop for a new screenshot after every
  small step. Only wait and look when the next step depends on what the screen will show.
- VAGUE WORDS ("this", "that", "here", "next", "now what", "your turn", "again", "done", "what should I click")
  are about the screen: look at the screenshot and the mouse position first, then answer about THAT.
- The SITUATION note (when there is one) tells you the app in front, the other open windows, the time and where
  your own little body is - use it, don't ask the user things it already says.
- When the task is done, or you're stuck, stop calling tools and give a short final message."""


def system_prompt(personality="pro"):
    text = ("You are Tin, an AI assistant that sits next to the user's mouse cursor on their Windows PC.\n"
            + PERSONAS.get(personality, PERSONAS["pro"]) + "\n\n" + RULES)
    try:
        mem = tools_extra.memories()
    except Exception:  # noqa: BLE001
        mem = []
    if mem:
        text += "\n\nThings the user asked you to remember (use them when relevant):\n- " + "\n- ".join(mem[-40:])
    return text


SYSTEM_PROMPT = system_prompt("pro")

_XY = {
    "x": {"type": "integer", "description": "X on the 0-1000 grid (0 = left edge, 1000 = right edge)"},
    "y": {"type": "integer", "description": "Y on the 0-1000 grid (0 = top edge, 1000 = bottom edge)"},
}
_CONFIRM = {
    "needs_confirmation": {
        "type": "boolean",
        "description": "True if this action is risky or hard to undo (send, delete, buy, submit, post...)",
    },
    "why": {"type": "string", "description": "Very short description of what this does, shown to the user, e.g. 'Click the Send button'"},
}

TOOLS = [
    {
        "name": "point_at",
        "description": "Fly Tin over to a spot on screen to show the user where something is. Does not click.",
        "input_schema": {"type": "object", "properties": {**_XY, "label": {"type": "string", "description": "Tiny label, e.g. 'Save button'"},
                                                          "speech": {"type": "string", "description": "your answer, read aloud"}},
                         "required": ["x", "y"]},
    },
    {
        "name": "draw",
        "description": "Whiteboard: draw on top of the user's screen to explain visually (like a teacher with a marker). "
                       "Use it whenever pointing out or explaining things on screen: highlight words like a marker pen, "
                       "circle the important item, arrow to it, underline a key line, box an area, add short labels. "
                       "1-6 shapes. ACCURACY: whenever the thing has visible text (a button label, link, tab, menu "
                       "item, a word or phrase on the page) put that exact text in 'target' - Tin then finds its "
                       "real position and fits the shape exactly; x,y are only a rough hint near it. For an arrow, "
                       "'target' is what it points at (x,y = where the arrow starts, or leave the start to Tin). "
                       "To DRAW A PICTURE right on the screen (a smiley, a cat, a sketch over a photo, a quick diagram "
                       "where the user is looking) use type 'sketch' with pen strokes - Tin draws it live like a pen. "
                       "Does not click anything. Drawings fade by themselves. Put what you say in 'speech' "
                       "(it's your final answer, read aloud at once).",
        "input_schema": {"type": "object", "properties": {"speech": {"type": "string"}, "shapes": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["highlight", "circle", "arrow", "box", "underline", "note", "sketch"]},
                "size": {"type": "integer", "description": "sketch: width of the drawing on the 0-1000 grid "
                         "(default 220); x,y = its centre"},
                "strokes": {"type": "array", "description": "sketch: a line drawing made of pen strokes, drawn "
                            "live on the screen. Coordinates 0-100 inside the sketch's square box (0,0 top-left). "
                            "Use 6-30 strokes; smooth curves need many points.", "items": {
                    "type": "object", "properties": {
                        "pts": {"type": "array", "items": {"type": "number"},
                                "description": "flat list x1,y1,x2,y2,... (0-100)"},
                        "closed": {"type": "boolean", "description": "join the end back to the start"},
                        "fill": {"type": "string", "description": "fill colour for a closed shape, e.g. 'gold'"},
                        "color": {"type": "string", "description": "line colour (name or #hex), default black-ish"},
                        "smooth": {"type": "boolean", "description": "round the corners (default true)"},
                        "width": {"type": "number", "description": "pen width, 1-12 (default 4)"}},
                    "required": ["pts"]}},
                "target": {"type": "string", "description": "exact visible text of what to mark, copied from the "
                           "screen (e.g. 'Save', 'Total due', 'Sign in'). Strongly preferred - makes it pixel-exact."},
                "x": {"type": "integer"}, "y": {"type": "integer"},
                "x2": {"type": "integer", "description": "arrow end / box corner / underline end"},
                "y2": {"type": "integer"},
                "r": {"type": "integer", "description": "circle radius on the 0-1000 grid (measured across the screen width; 20 is a small circle)"},
                "label": {"type": "string", "description": "short text (max ~8 words)"},
                "color": {"type": "string", "enum": ["cyan", "yellow", "green", "red", "white"]},
            }, "required": ["type"]}}}, "required": ["shapes"]},
    },
    {
        "name": "whiteboard",
        "description": (
            "Open a small whiteboard and draw on it step by step to EXPLAIN something, like a teacher. Use it when "
            "the user asks how something works, what something is, to compare, or for diagrams. Board: 1000 wide x "
            "600 tall (x right, y down). KEEP IT SHORT: 4-14 elements.\n"
            "1) REAL THINGS (objects, animals, machines, body parts, places, products, '3D models'): use ONE "
            "'picture' element - an image AI draws it beautifully in seconds. {type:'picture', prompt:'what to show, "
            "concrete and visual, e.g. a cutaway of a four-stroke car engine', style: illustration|3d|sketch|diagram|"
            "photo ('3d' for 3D models/objects), x:40, y:60, w:480, h:500, parts:['piston','spark plug',...] (2-6 "
            "parts to label - Tin finds them in the picture and draws arrows to them itself)}. Then 1-3 short 'text' "
            "lines on the other side if useful. Never draw real objects yourself with paths.\n"
            "2) DATA: 'chart' (kind bar|line|pie, x,y,w,h, labels, values or series:[{name,values,color}], title).\n"
            "3) PROCESSES/DECISIONS: 'flow' (x,y,w,h, direction down|right, nodes:[{id,text,shape box|round|diamond,"
            "color}], edges:[[from,to,label]]).\n"
            "4) MATHS: 'equation' (x,y,text like 'x^2 + y_1 = sqrt(a)', size, box). GEOMETRY/SOLIDS you can turn with "
            "the mouse: sphere (x,y,r), cube/box (x,y,w), cylinder/cone/pyramid/capsule (x,y,w,h), torus, axes3d "
            "(x,y,len); color, material glossy|matte|metal, rot, tilt, lift, label. Ready-made turnable models: "
            "{type:'model', name: rocket|house|tree|snowman|table|robot|car|plane|chair|atom|planet|lamp|cup|castle|"
            "tank|boat, x, y, scale, color, label}. NEW OBJECTS (anything not ready-made - a drone, guitar, bike, phone, "
            "desk...): BUILD it: {type:'model', name:'drone', x, y, label, build:[{part:'body', type:'box', w:110, "
            "h:22, depth:110, lift:40, color:'#2B2F36'}, {part:'arm', type:'cylinder', w:9, h:270, tilt:90, rot:45, "
            "mid:50}, {part:'rotor', type:'cylinder', w:70, h:3, lift:62, dx:95, dz:95}, ...]} - 6-25 parts in real "
            "proportions; lift = height of the part's bottom above the ground (or mid = height of its centre), dx = "
            "right(+)/left(-), dz = back(+)/front(-) from the model's centre; sizes like the solids (w, h, depth, r); "
            "tilt:90 lays a cylinder/capsule on its side, rot turns it; types sphere|box|cylinder|cone|pyramid|"
            "capsule|torus|lathe (profile). Name parts so they can be edited and clicked. Tin keeps what you build: "
            "next time {type:'model', name:'drone'} alone draws it again.\n"
            "5) CIRCUITS: resistor, capacitor, battery, led, diode, bulb, switch, inductor, fuse, ammeter, voltmeter "
            "(x,y,x2,y2), wire (points), ground, dot.\n"
            "Also: text (x,y,text,size small|normal|big,color), arrow/line (x,y,x2,y2), rect, circle, curve. Use dark "
            "ink colours for text (black, navy, blue, red, green). Give every element a short 'say' line when "
            "teaching step by step. "
            "INTERACTIVE (use it when it makes the idea click, like a great teacher):\n"
            "- Clicks: every labelled part can be clicked to ask about it; name parts with 'part'.\n"
            "- Sliders: controls [{var:'V',label:'Voltage',min:0,max:24,step:0.5,value:12,unit:'V'}] and make "
            "elements follow them with live [{field:'x2', expr:'300+V*20'}]; text/label may hold {V} or "
            "{V/6:.2f}. Maths: + - * / ** sin cos sqrt abs min max clamp lerp ease "
            "spring tri saw pi.\n"
            "- Moving examples: animate:true, loop:3, and live exprs using t (seconds), e.g. a box sliding with "
            "x:'100+700*ease(clamp(t/1.5))' vs a spring 'x':'100+700*spring(t/1.5)'.\n"
            "- Flow: flow:true on a wire/pipe/arrow = moving dots (current, fluid, data); flow_speed e.g. 'V*12'.\n"
            "- Tap actions (when they want to tap/click something and see it DO something): tap:'shoot' (a shell "
            "flies out and explodes; on a tank model it comes from the barrel), 'launch' (a rocket lifts off with "
            "flames and smoke), 'fly' (a plane/bird flies away), 'drive' (a car drives off and back), 'jump', "
            "'bounce' (a ball), 'spin', 'grow', 'explode' (it BREAKS APART into its own parts - roof, walls, door... "
            "fly off spinning, then rebuild), 'burst' (just a blast), 'shake', 'pulse', 'light' (switch it ON/OFF: "
            "a lamp's bulb glows and shines a beam, a circuit board's LEDs glow - lamp and pcb models get it by "
            "default). 'Light the lamp' / 'turn it on' = draw the lamp with tap:'light' and tell them to tap it.\n"
            "- REAL electronics: when they want a real circuit / PCB / board in 3D (not a schematic), use "
            "{type:'model', name:'pcb'} (green board with copper tracks, chip, resistors, capacitors, LEDs, "
            "header, USB plug, button; 'arduino' = blue board). Recolour parts with colors:{leds:'#2F6BFF'}. "
            "Only draw a schematic (wires, symbols) when they ask for a diagram or schematic.\n"
            "- REAL 3D circuits you can switch on (like a circuit kit): models battery, switch, bulb, led, resistor, "
            "motor, fan, breadboard, pcb. Put them in a loop and join them with {type:'wire', points:[[x,y],[x,y],...]} elements (corners at the parts' ends), "
            "flow:true, flow_speed:'power*120' (current only flows when it's on). The switch model has tap:'power' "
            "by default: tapping it turns the WHOLE circuit on/off - every bulb, LED and lamp lights together and "
            "the variable power goes 0 -> 1, so you can also use show_if:'power>0.5' (e.g. a 'ON' label, a spinning "
            "motor's motion lines) and live exprs with power. Tell them: 'tap the switch'.\n"
            "- Night / lights: tap:'light' on a house lights its windows; on a car its lights. Be smart: when they describe "
            "what a thing does ('an exploding house', 'a rocket that takes off', 'a car that drives'), build it AND "
            "give it the matching tap, and tell them to tap it. Put tap on the model or part "
            "that should react. Custom tap animations: any live expr / show_if can use tap = seconds since the tap (99 before), "
            "e.g. {type:'circle', x:500, y:300, live:[{field:'r', expr:'10+tap*120'}], show_if:'tap<0.6'}.\n"
            "- show_if:'expr' draws an element only while the expression is true.\n"
            "- EVERY element MUST have a 'type' (model, arrow, text...). A 3D tank: {type:'model', name:'tank', x:500, "
            "y:420, scale:1.2, label:'Tank', tap:'shoot'}.\n"
            "- 3D QUALITY: models have NAMED PARTS you can change one by one with edits:[{part, taller, wider, bigger, "
            "remove, color, raise}] (house: base, walls, trim, roof, chimney, step, door, knob, frames, window; "
            "tank: tracks, wheels, body, turret, barrel, hatch, antenna; car: wheels, hubs, body, cabin, bumpers, "
            "lights, taillights; rocket: flame, nozzle, fins, body, stripe, window, nose; tree: trunk, leaves). A "
            "taller part lifts what's on top of it. House storeys: floors:2. 'Make the chimney taller' = the SAME "
            "house with edits:[{part:'chimney', taller:2}] - never a bigger or second house. Round things (vase, bottle, "
            "cup, bowl, lamp, chess piece, column): models vase/bottle/bowl/pawn/wine glass, or {type:'lathe', x, y, "
            "profile:[[radius,height],...] bottom to top, color, material, pattern} - a potter's-wheel shape. Custom "
            "objects: build them from solids that share a 'group' and stand on each other with 'lift'; give parts "
            "pattern bricks|tiles|wood|panels|stone|glass and material glossy|matte|metal|glass for realism.\n"
            "- THINK FIRST: before drawing, picture the object as parts with real proportions (what sits on what, "
            "how big each part is), then draw exactly that.\n"
            "- Lessons: stage 1,2,3 on elements = Next/Back steps. Quiz: quiz [{q:'Tap the relief valve', "
            "answer:'relief valve', explain:'...'}] (answer = a part's name).\n"
            "- Comparisons: up to 3 cards side by side: card:0/1 on elements + card_titles (each card has its own "
            "1000x600 board).\n"
            "ALWAYS put your spoken explanation (1-3 short "
            "sentences) in 'speech' - it is read aloud immediately while the board draws, and it is your final "
            "answer, so don't call any more tools after this."),
        "input_schema": {"type": "object", "properties": {
            "speech": {"type": "string", "description": "What you say out loud while it draws (1-3 sentences)"},
            "title": {"type": "string"},
            "elements": {"type": "array", "items": {"type": "object", "properties": {
                "type": {"type": "string", "enum": ["path", "polygon", "curve", "line", "arrow", "rect", "circle",
                                                    "ellipse", "text", "wire", "dot", "ground", "resistor",
                                                    "capacitor", "battery", "led", "diode", "bulb", "switch",
                                                    "inductor", "fuse", "ammeter", "voltmeter", "chart", "flow",
                                                    "equation", "sphere", "cube", "box", "cylinder", "cone",
                                                    "pyramid", "capsule", "torus", "card", "axes3d", "model",
                                                    "lathe", "picture", "hotspot"]},
                "prompt": {"type": "string", "description": "picture: what the image should show (concrete, visual)"},
                "style": {"type": "string", "enum": ["illustration", "3d", "sketch", "diagram", "photo"],
                          "description": "picture: look ('3d' = a 3D model render)"},
                "parts": {"type": "array", "items": {"type": "string"},
                          "description": "picture: 2-6 parts to label - Tin finds them and draws the arrows"},
                "name": {"type": "string",
                         "description": "model: a ready-made one (rocket, house, tree, snowman, table, robot, car, "
                                        "plane, chair, atom, planet, lamp, cup, castle, tank, boat, vase, bottle, "
                                        "bowl, pawn, wine glass, pcb, arduino, battery, switch, bulb, led, resistor, "
                                        "motor, fan, breadboard), one you built before, or a new one with 'build'"},
                "build": {"type": "array", "description": "model: the parts of a NEW object you build yourself",
                          "items": {"type": "object", "properties": {
                              "part": {"type": "string"},
                              "type": {"type": "string", "enum": ["sphere", "box", "cylinder", "cone", "pyramid",
                                                                  "capsule", "torus", "lathe"]},
                              "w": {"type": "number"}, "h": {"type": "number"}, "depth": {"type": "number"},
                              "r": {"type": "number"}, "lift": {"type": "number"}, "mid": {"type": "number"},
                              "dx": {"type": "number"}, "dz": {"type": "number"}, "tilt": {"type": "number"},
                              "rot": {"type": "number"}, "color": {"type": "string"},
                              "material": {"type": "string", "enum": ["glossy", "matte", "metal", "glass"]},
                              "pattern": {"type": "string"},
                              "profile": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}},
                              "required": ["type"]}},
                "floors": {"type": "integer", "description": "model house: number of storeys (1-4)"},
                "edits": {"type": "array", "description": "model: change single named parts", "items": {
                    "type": "object", "properties": {
                        "part": {"type": "string", "description": "e.g. chimney, roof, walls, door, window, wheels"},
                        "taller": {"type": "number", "description": "height x this (2 = twice as tall)"},
                        "wider": {"type": "number"}, "bigger": {"type": "number"},
                        "remove": {"type": "boolean"}, "color": {"type": "string"},
                        "raise": {"type": "number", "description": "move up by this many units"}},
                    "required": ["part"]}},
                "profile": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                            "description": "lathe: the side outline [[radius, height], ...] from the bottom up"},
                "pattern": {"type": "string", "enum": ["bricks", "tiles", "wood", "panels", "stone", "glass"],
                            "description": "3D surface texture"},
                "scale": {"type": "number", "description": "model: size, 1 = normal"},
                "depth": {"type": "number", "description": "3D box: depth (default = w)"},
                "material": {"type": "string", "enum": ["glossy", "matte", "metal"]},
                "rot": {"type": "number", "description": "3D: turn in degrees"},
                "tilt": {"type": "number", "description": "3D: lean sideways in degrees"},
                "lift": {"type": "number", "description": "3D: height above the table"},
                "len": {"type": "number", "description": "axes3d: axis length"},
                "w": {"type": "number"}, "h": {"type": "number"},
                "kind": {"type": "string", "enum": ["bar", "line", "pie"]},
                "labels": {"type": "array", "items": {"type": "string"}},
                "values": {"type": "array", "items": {"type": "number"}},
                "series": {"type": "array", "items": {"type": "object", "properties": {
                    "name": {"type": "string"}, "color": {"type": "string"},
                    "values": {"type": "array", "items": {"type": "number"}}}}},
                "direction": {"type": "string", "enum": ["down", "right"]},
                "nodes": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "text": {"type": "string"}, "color": {"type": "string"},
                    "shape": {"type": "string", "enum": ["box", "round", "diamond"]}}}},
                "edges": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
                "box": {"type": "boolean"},
                "d": {"type": "string", "description": "path: SVG path data in board units"},
                "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                           "description": "polygon / curve / wire: [[x,y],...]"},
                "x": {"type": "number"}, "y": {"type": "number"},
                "x2": {"type": "number"}, "y2": {"type": "number"}, "r": {"type": "number"},
                "fill": {"type": "string", "description": "fill colour (path, polygon, rect, circle, ellipse)"},
                "stroke": {"type": "string", "description": "outline colour, or 'none'"},
                "color": {"type": "string", "description": "ink colour for lines, arrows, text, symbols"},
                "width": {"type": "number", "description": "line width, default 3"},
                "shade": {"type": "string", "enum": ["round", "radial", "linear", "none"]},
                "opacity": {"type": "number"},
                "radius": {"type": "number", "description": "rect: rounded corners"},
                "arrow": {"type": "boolean", "description": "curve: arrowhead at the end"},
                "text": {"type": "string"},
                "size": {"type": "string", "enum": ["small", "normal", "big"]},
                "label": {"type": "string"},
                "say": {"type": "string", "description": "one short sentence said while this part is drawn"},
                "part": {"type": "string", "description": "name of this part (what a click on it asks about)"},
                "ask": {"type": "string", "description": "the question a click on this part asks (optional)"},
                "stage": {"type": "integer", "description": "lesson step 1, 2, 3... (Next/Back buttons)"},
                "card": {"type": "integer", "description": "which card it goes on (0, 1, 2) for side-by-side cards"},
                "flow": {"type": "boolean", "description": "wire/line/arrow/curve: dots flow along it"},
                "tap": {"type": "string", "enum": ["explode", "shoot", "launch", "fly", "drive", "jump", "bounce",
                                                   "spin", "grow", "burst", "shake", "pulse", "light", "power", "clock"],
                        "description": "what happens when this part is tapped"},
                "show_if": {"type": "string", "description": "only draw while true, e.g. 'tap<0.6' or 'V>12'"},
                "flow_speed": {"type": "string", "description": "flow dots speed, a number or expression e.g. 'V*12'"},
                "live": {"type": "array", "description": "fields that follow sliders / the clock t",
                         "items": {"type": "object", "properties": {
                             "field": {"type": "string", "description": "e.g. x, y, x2, y2, r, w, h, rot, values"},
                             "expr": {"type": "string", "description": "maths, e.g. '200+V*20' or "
                                      "'100+700*ease(clamp(t/1.5))'"}}, "required": ["field", "expr"]}},
            }, "required": ["type"]}},
            "controls": {"type": "array", "description": "sliders under the board",
                         "items": {"type": "object", "properties": {
                             "var": {"type": "string"}, "label": {"type": "string"}, "min": {"type": "number"},
                             "max": {"type": "number"}, "step": {"type": "number"}, "value": {"type": "number"},
                             "unit": {"type": "string"}}, "required": ["var", "min", "max"]}},
            "animate": {"type": "boolean", "description": "run the clock t (seconds) so 'live' fields with t move"},
            "loop": {"type": "number", "description": "with animate: start again every this many seconds"},
            "quiz": {"type": "array", "description": "tap-the-part questions after it's drawn",
                     "items": {"type": "object", "properties": {
                         "q": {"type": "string"}, "answer": {"type": "string", "description": "the part's name"},
                         "explain": {"type": "string"}}, "required": ["q", "answer"]}},
            "card_titles": {"type": "array", "items": {"type": "string"},
                            "description": "titles of side-by-side cards (elements say card: 0/1/2)"},
        }, "required": ["elements"]},
    },
    {
        "name": "zoom",
        "description": "Get a sharp close-up of part of the screen, with a fine position grid that uses the same 0-1000 "
                       "numbers. Use it BEFORE clicking or circling anything small (icons, small buttons, tabs, menu "
                       "items, links) or when unsure, then use the exact numbers you read off the close-up. Not needed "
                       "for draw when the thing has visible text: give it as 'target' instead (exact and faster).",
        "input_schema": {"type": "object", "properties": {**_XY, "span": {"type": "integer", "description":
                         "How much to show, in grid units (default 160; 80 = very close, 300 = wider)"}},
                         "required": ["x", "y"]},
    },
    {
        "name": "clear_drawings",
        "description": "Remove everything drawn on the screen.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "click",
        "description": ("Click something. ALWAYS fill 'target' with the exact words written on the button, link, tab, "
                        "menu item or field (or its name from Windows' list) - Tin then clicks the real thing exactly. "
                        "x, y are your best guess of where it is."),
        "input_schema": {"type": "object", "properties": {
            "target": {"type": "string", "description": "Exact visible label/name of what you're clicking, e.g. 'Save', "
                                                        "'Search', 'File'. Empty only for unlabelled spots."},
            **_XY,
            "button": {"type": "string", "enum": ["left", "right"], "default": "left"},
            "double": {"type": "boolean", "default": False},
            **_CONFIRM}, "required": ["x", "y", "why"]},
    },
    {
        "name": "type_text",
        "description": "Type text at the current keyboard focus. Click the field first if needed. Use \\n for Enter.",
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}, **_CONFIRM}, "required": ["text", "why"]},
    },
    {
        "name": "press_keys",
        "description": "Press a key or key combo, e.g. ['enter'], ['ctrl','s'], ['alt','tab'], ['win'].",
        "input_schema": {"type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}}, **_CONFIRM},
                         "required": ["keys", "why"]},
    },
    {
        "name": "scroll",
        "description": "Scroll at a point. Positive amount scrolls up, negative scrolls down (1 = one notch).",
        "input_schema": {"type": "object", "properties": {**_XY, "amount": {"type": "integer"}}, "required": ["x", "y", "amount"]},
    },
    {
        "name": "open",
        "description": "Open a website URL, a file path, or an app by name (e.g. 'notepad', 'excel', 'https://google.com').",
        "input_schema": {"type": "object", "properties": {"target": {"type": "string"}, **_CONFIRM}, "required": ["target", "why"]},
    },
    {
        "name": "drag",
        "description": "Press the mouse at one point, drag to another and let go (move a game piece, a card, a "
                       "slider, a file).",
        "input_schema": {"type": "object", "properties": {**_XY, "x2": {"type": "integer", "description": "End X (0-1000)"},
                                                          "y2": {"type": "integer", "description": "End Y (0-1000)"},
                                                          **_CONFIRM},
                         "required": ["x", "y", "x2", "y2", "why"]},
    },
    {
        "name": "hold_keys",
        "description": "GAMES that move with keys (WASD, arrows, 3D): HOLD keys together for a while - e.g. "
                       "['w'] 1.5 s to walk forward, ['shift','w'] to sprint, ['w','space'] to run and jump, "
                       "['a'] to strafe - optionally turning the camera meanwhile (look_x: + right / - left, about "
                       "400 = a quarter turn; look_y: + down / - up) and clicking (attack/use). Games notice these "
                       "keys (real scan codes). Use short bursts (0.2-2 s), then look again.",
        "input_schema": {"type": "object", "properties": {
            "keys": {"type": "array", "items": {"type": "string"}},
            "seconds": {"type": "number"},
            "look_x": {"type": "integer"}, "look_y": {"type": "integer"},
            "click": {"type": "string", "enum": ["", "left", "right"]}}, "required": ["keys", "seconds"]},
    },
    {
        "name": "wait",
        "description": "Wait for something to load, then get a new screenshot.",
        "input_schema": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]},
    },
    {
        "name": "look",
        "description": "Take a fresh screenshot without doing anything.",
        "input_schema": {"type": "object", "properties": {}},
    },
]

TOOLS += tools_extra.TOOLS + tools_more.TOOLS + [{
    "name": "pin_note",
    "description": "Pin a small sticky note on the user's screen that stays until they close it (a reminder, number, "
                   "formula, short list). Use for 'pin this', 'keep this on my screen'.",
    "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
}, {
    "name": "live_translate",
    "description": "Turn live screen translation on or off: subtitles at the bottom of the screen translating "
                   "foreign text/videos into a language, refreshed every few seconds (stops after 5 minutes).",
    "input_schema": {"type": "object", "properties": {"on": {"type": "boolean"},
                                                      "language": {"type": "string", "description": "default English"}},
                     "required": ["on"]},
}]
NO_SCREENSHOT = {"point_at", "draw", "clear_drawings", "whiteboard", "zoom"} | (tools_extra.NAMES - {"switch_window", "open_path"}) | (tools_more.NAMES - {"outlook_draft"}) | {"live_translate", "pin_note"}

DISPLAY_ONLY = {"whiteboard", "draw", "point_at", "clear_drawings"}
FAST_TOOLS = {"whiteboard", "open", "live_translate", "pin_note"} | tools_extra.NAMES | tools_more.NAMES

# ---- send the AI only the tools this request needs ----
# Sending all ~55 tools (~9K tokens) with every request used up Groq's free 8K-tokens-a-minute in one go, and small
# free models pick worse when they have to read that many. So: the screen tools always, plus the few whose name or
# description matches the request. If those aren't enough, the AI calls more_tools and gets the full list.
CORE_TOOLS = {"point_at", "click", "type_text", "press_keys", "scroll", "open", "look", "zoom", "wait",
              "switch_window"}
MORE_TOOLS = {"name": "more_tools",
              "description": "Call this (alone) ONLY if none of your tools can do what the user asked. "
                             "You'll get the full list of Tin's tools.",
              "input_schema": {"type": "object", "properties": {}}}
_STOP = set("the a an and or to of in on for with my me this that it is be do can you your please what how".split())


def _words(t):
    return {w for w in re.findall(r"[a-z\u0600-\u06ff]{3,}", (t or "").lower().replace("_", " ")) if w not in _STOP}


_SHORT_CONFIRM = {"needs_confirmation": "True if risky/hard to undo (send, delete, buy, submit, post)",
                  "why": "Very short label shown to the user, e.g. 'Click Send'"}
_COMPACT = {}


def _squeeze(t):
    t = re.sub(r"[ \t]+", " ", t or "")
    return re.sub(r" ?\n[ \n]*", "\n", t).strip()  # keep single line breaks (the whiteboard manual is split on them)


def _compact_schema(o, drop_desc):
    """Copy of a schema with spaces squeezed, the shared confirm texts shortened and - inside the whiteboard's
    element list, which the tool's own description already explains field by field - field descriptions dropped.
    Field names, types and enums all stay, so every provider still sees the full shape."""
    if isinstance(o, list):
        return [_compact_schema(x, drop_desc) for x in o]
    if not isinstance(o, dict):
        return o
    out = {}
    for k, v in o.items():
        if k == "description" and isinstance(v, str):
            if not drop_desc:
                out[k] = _squeeze(v)
            continue
        if k == "properties" and isinstance(v, dict):
            props = {}
            for pk, pv in v.items():
                pv2 = _compact_schema(pv, drop_desc)
                if pk in _SHORT_CONFIRM and isinstance(pv2, dict) and "description" in pv2:
                    pv2["description"] = _SHORT_CONFIRM[pk]
                props[pk] = pv2
            out[k] = props
        else:
            out[k] = _compact_schema(v, drop_desc)
    return out


def compact_tool(t):
    """The same tool, fewer tokens (cached)."""
    key = t["name"]
    got = _COMPACT.get(key)
    if got is not None and got[0] is t:
        return got[1]
    try:
        schema = t.get("input_schema") or {}
        if key == "whiteboard":
            props = dict(schema.get("properties") or {})
            el = props.get("elements")
            schema = dict(schema)
            if isinstance(el, dict):
                props["elements"] = {k: (_compact_schema(v, True) if k == "items" else v) for k, v in el.items()}
            schema["properties"] = props
        c = {"name": key, "description": _squeeze(t.get("description", "")),
             "input_schema": _compact_schema(schema, False)}
    except Exception:  # noqa: BLE001
        c = t
    _COMPACT[key] = (t, c)
    return c


# The whiteboard's manual is long; most boards need only a part of it. Core parts always go; each extra part goes
# only when the request is about it (a circuit gets the circuit part, "a house I can blow up" gets 3D + taps...).
_WB_GROUPS = [
    ("circuit", r"circuit|resistor|capacitor|\bled\b|leds|battery|pcb|arduino|electr|current|voltage|volt|amp|"
                r"wire|switch|bulb|lamp|motor|fan|breadboard|schematic|power|كهرب|دائرة"),
    ("interactive", r"how|work|explain|simulat|interactiv|slider|adjust|change|animat|mov|flow|speed|faster|"
                    r"slower|play|control|what happens|اشرح|ازاي|كيف"),
    ("tap", r"tap|click|press|explod|blow|launch|take.?off|shoot|fire|fly|drive|light|night|turn on|switch on|"
            r"jump|bounce|spin|grow|burst|shake|pulse|انفجار|اطلق"),
    ("3d", r"3d|model|house|home|building|tank|car|rocket|tree|vase|bottle|cup|bowl|lamp|chess|pawn|column|robot|"
           r"plane|boat|castle|taller|bigger|wider|chimney|roof|floor|storey|build|make|shape|object|بيت|عربية"),
    ("lesson", r"lesson|step|quiz|test me|teach|learn|compar|\bvs\b|versus|differen|درس|قارن|الفرق"),
]
_WB_BULLETS = [("Clicks", "interactive"), ("Sliders", "interactive"), ("Moving", "interactive"),
               ("Flow", "interactive circuit"), ("Tap actions", "tap"), ("REAL electronics", "circuit"),
               ("REAL 3D circuits", "circuit"), ("Night", "tap"), ("show_if", "interactive tap"),
               ("EVERY element", ""), ("3D QUALITY", "3d"), ("THINK FIRST", ""), ("Lessons", "lesson"),
               ("Comparisons", "lesson")]


def whiteboard_manual(desc, text):
    """The whiteboard description with only the parts this request needs (the full one if anything looks odd)."""
    try:
        t = (text or "").lower()
        on = {g for g, rx in _WB_GROUPS if re.search(rx, t)}
        a = desc.index("5) CIRCUITS")
        b = desc.index("Also: text")
        c = desc.index("INTERACTIVE (")
        d = desc.index("\n- ", c)
        e = desc.rindex("\nALWAYS")
        out = desc[:a] + (desc[a:b] if "circuit" in on else "") + desc[b:d]
        for chunk in desc[d + 3:e].split("\n- "):
            groups = next((g for k, g in _WB_BULLETS if chunk.startswith(k)), None)
            if groups is None or groups == "" or on & set(groups.split()):
                out += "\n- " + chunk
        return out + desc[e:]
    except Exception:  # noqa: BLE001
        return desc


_DRAWING = re.compile(r"\b(draw|sketch|whiteboard|board|diagram|explain|teach|show me|3d|chart|graph|model|"
                      r"illustrat\w*|solve|homework|question|problem|equation|quiz|circuit|how does|how do|build|explod|animat|"
                      r"simulat|interactive|"
                      r"ارسم|رسم|اشرح|حل|السؤال)", re.I)


def pick_tools(text, base, keep=7):
    out = []
    picked = _pick_tools(text, base, keep)
    if _DRAWING.search(text or ""):  # a drawing request: make sure the drawing tools are there
        have = {t["name"] for t in picked}
        extra = [t for t in base if t["name"] in ("whiteboard", "draw") and t["name"] not in have]
        picked = picked[:-1] + extra + picked[-1:] if picked and picked[-1]["name"] == "more_tools" else picked + extra
    for t in picked:
        if t["name"] in ("whiteboard", "draw") and not _DRAWING.search(text or ""):
            continue  # only matched a common word like "open" - not a drawing request
        c = compact_tool(t)
        if c["name"] == "whiteboard":
            c = dict(c, description=whiteboard_manual(c["description"], text))
        out.append(c)
    return out


def _pick_tools(text, base, keep=7):
    """The tools for this request: core + the best keyword matches (+ more_tools). Falls back to all on error."""
    try:
        want = _words(text)
        if not want:
            return [t for t in base if t["name"] in CORE_TOOLS] + [MORE_TOOLS]
        scored = []
        for t in base:
            if t["name"] in CORE_TOOLS:
                continue
            name_w = _words(t["name"])
            desc_w = _words(t.get("description", "")[:400])
            sc = 3 * len(want & name_w) + len(want & desc_w)
            if sc:
                scored.append((sc, t["name"]))
        top = {n for _sc, n in sorted(scored, reverse=True)[:keep]}
        return [t for t in base if t["name"] in CORE_TOOLS or t["name"] in top] + [MORE_TOOLS]
    except Exception:  # noqa: BLE001
        return list(base)


RISKY_WORDS = ("send", "delete", "remove", "buy", "pay", "purchase", "order", "submit", "post", "publish",
               "transfer", "uninstall", "format", "shutdown", "restart", "sign out", "log out",
               "ارسال", "إرسال", "حذف", "شراء", "دفع")

MAX_STEPS = 30

# ---- game mode: "play this game", "play chess for me", "beat this sudoku" ----
GAME_RX = re.compile(r"\b(?:play|beat|win|finish|solve)\b.{0,30}\b(?:game|chess|checkers|draughts|tic.?tac.?toe|"
                     r"x ?and ?o|solitaire|sudoku|wordle|minesweeper|2048|connect ?(?:4|four)|uno|cards?|puzzle|"
                     r"match|round|level|backgammon|reversi|othello|mahjong|crossword)\b|"
                     r"\b(?:play|beat) (?:this|it|him|her|them|the computer|the bot)(?: for me)?\b(?!.{0,15}(?:song|music|video|track))|"
                     r"العب|اكسب", re.I)
GAME_STEPS = 400          # moves (and looks) in one game at most
GAME_MINUTES = 25
GAME_NOTE = (
    "GAME MODE - you are playing the game on the screen for the user, to WIN.\n"
    "- Each turn: study the newest screenshot, work out the state of the game and whose turn it is.\n"
    "- On your turn make ONE good move: click (chess: click the piece, then its square), drag (cards, pieces) or "
    "press keys. Use zoom when squares/cards are small, and the Windows list of buttons when it helps.\n"
    "- After your move call wait (1-3 s) so the opponent / the game can answer, then look and play again. NEVER "
    "stop after one move - keep playing turn after turn.\n"
    "- Play WELL, think ahead: chess - develop pieces, castle, never leave a piece undefended, take free pieces, "
    "check for the opponent's threats before moving; tic-tac-toe - win, else block, else centre, else a corner; "
    "sudoku/2048/minesweeper/solitaire/wordle - the standard best strategy.\n"
    "- Don't ask the user anything and don't chat - at most a few words per move.\n"
    "- MOVEMENT games (WASD / arrows / 3D - Minecraft, open worlds, platformers): you only see the screen every few "
    "seconds, so move in short bursts with hold_keys (walk, sprint, jump, turn with look_x), then look again. Do "
    "the slow things well: walk somewhere, explore, follow a path, gather, build, solve a level step by step. You "
    "CAN'T fight, dodge or race in real time - if that's what the game needs, say in one line: 'That needs quick "
    "reflexes - say \"game controls on\" and steer me by voice.' and stop.\n"
    "- ONLY when the game has ended (won, lost, draw, 'game over' screen) reply with one line starting 'GAME OVER:' "
    "and the result. Don't start a new game unless the user asked for several.\n"
    "The user asked: ")


def is_game(text):
    return bool(GAME_RX.search(text or "")) and "The user highlighted this text" not in (text or "")
KEEP_IMAGES = 3  # the newest screenshot, its sharp close-up and the one before (to see what changed)


COMMAND_LIMIT_S = 180  # one request may think/act this long (time waiting for your OK doesn't count)


GUARDED = {"click", "type_text", "press_keys", "scroll", "drag", "hold_keys"}  # steps that need the right window


class Stopped(Exception):
    pass


class TimedOut(Stopped):
    """The request ran past COMMAND_LIMIT_S, so it stopped itself instead of blocking the next one."""


def describe(name, inp):
    why = inp.get("why")
    if why:
        return why
    if name == "click":
        return f"Click at ({inp.get('x')}, {inp.get('y')})"
    if name == "hold_keys":
        return f"Hold {'+'.join(inp.get('keys') or [])} for {inp.get('seconds', 0.6)} s"
    if name == "drag":
        return f"Drag ({inp.get('x')}, {inp.get('y')}) to ({inp.get('x2')}, {inp.get('y2')})"
    if name == "type_text":
        t = inp.get("text", "")
        return f'Type "{t[:60]}{"..." if len(t) > 60 else ""}"'
    if name == "press_keys":
        return "Press " + " + ".join(inp.get("keys", []))
    if name == "open":
        return f"Open {inp.get('target')}"
    return name


def is_risky(name, inp):
    if inp.get("needs_confirmation"):
        return True
    text = " ".join(str(v) for v in inp.values()).lower()
    keys = [k.lower() for k in inp.get("keys", [])]
    if name == "press_keys" and (keys in (["alt", "f4"], ["ctrl", "w"], ["shift", "delete"], ["ctrl", "q"])
                                 or ("ctrl" in keys and "shift" in keys and ("w" in keys or "q" in keys))):
        return True  # closing a window / the whole browser: always ask first
    return any(w in text for w in RISKY_WORDS)


def _image_block(shot):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": shot.b64_jpeg()}}


def _image_block_pil(img):
    import base64
    import io

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=80)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode("ascii")}}


def _sketch_to_screen(sh, shot):
    """A 'sketch' shape (strokes in a 0-100 box) -> real screen-pixel paths, centred on x,y."""
    size = shot.len_to_screen(max(40, min(900, float(sh.get("size") or 220))))
    if "x" in sh or "y" in sh:
        cx, cy = shot.to_screen(sh.get("x", 500), sh.get("y", 500))
    else:
        cx, cy = winutil.cursor_pos()
    sw, shh = shot.screen
    ox, oy = shot.origin
    left = min(max(ox, cx - size / 2), ox + sw - size)  # keep it all on screen
    top = min(max(oy, cy - size / 2), oy + shh - size)
    paths = []
    for st in (sh.get("strokes") or [])[:80]:
        try:
            nums = [float(v) for v in (st.get("pts") or [])][:400]
        except Exception:  # noqa: BLE001
            continue
        pts = [(left + max(-10, min(110, nums[i])) / 100 * size, top + max(-10, min(110, nums[i + 1])) / 100 * size)
               for i in range(0, len(nums) - 1, 2)]
        if not pts:
            continue  # (a single point is drawn as a dot - eyes, freckles...)
        paths.append({"pts": pts, "closed": bool(st.get("closed")), "fill": st.get("fill") or "",
                      "color": st.get("color") or sh.get("color") or "", "smooth": st.get("smooth", True),
                      "width": max(1.0, min(12.0, float(st.get("width") or 4)))})
    if not paths:
        return None
    return {"type": "sketch", "paths": paths, "x": int(left + size / 2), "y": int(top + size / 2),
            "rect": (int(left), int(top), int(left + size), int(top + size)), "label": sh.get("label", "")}


def _snap_click(shot, sx, sy, target=""):
    """Turn the AI's rough guess into the real spot, asking Windows (UI Automation) where things actually are:
      1) a named target ('Save') -> the centre of that exact button/link/field, nearest the guess
      2) otherwise, a guess that lands just beside a button -> the middle of the closest button
    Never moves the click far from what the AI meant. Returns (x, y, how)."""
    try:
        import screenfind
    except Exception:  # noqa: BLE001
        return sx, sy, ""
    W, H = shot.screen
    far = max(W, H) * 0.35  # a "match" further than this from the guess is probably a different thing
    if target.strip():
        try:
            got = screenfind.find(target, hint=(sx, sy))
            if got and got.get("how") in ("exact", "text"):
                l, t, r, b = screenfind.union(got["rects"])
                cx, cy = (l + r) // 2, (t + b) // 2
                if ((cx - sx) ** 2 + (cy - sy) ** 2) ** 0.5 <= far or got.get("how") == "exact":
                    return cx, cy, "named"
        except Exception:  # noqa: BLE001
            pass
    try:  # already on a button/field? aim for its middle (edges miss easily)
        rc = screenfind.element_at(sx, sy, max_w=320, max_h=80)
        if rc:
            return (rc[0] + rc[2]) // 2, (rc[1] + rc[3]) // 2, "inside"
    except Exception:  # noqa: BLE001
        pass
    try:  # just beside one: the closest clickable thing within a small radius
        best, bd = None, max(W, H) * 0.03
        for kind, _n, (l, t, r, b) in screenfind.ui_map(time_limit=0.8):
            if kind == "text":
                continue
            dx = max(l - sx, 0, sx - r)
            dy = max(t - sy, 0, sy - b)
            d = (dx * dx + dy * dy) ** 0.5
            if d < bd:
                best, bd = ((l + r) // 2, (t + b) // 2), d
        if best:
            return best[0], best[1], "nearest"
    except Exception:  # noqa: BLE001
        pass
    return sx, sy, ""


def _screen_extras(shot, sharp=True):
    """What goes with a screenshot so the AI sees better: Windows' own list of buttons/menus/links (exact names and
    places) and, when the screen picture was shrunk, a full-sharpness close-up round the mouse."""
    out = []
    try:
        import screenfind

        items = screenfind.ui_map()
        if items:
            bits = []
            for kind, name, (l, t, r, b) in items:
                gx, gy = shot.to_grid((l + r) / 2, (t + b) / 2)
                if 0 <= gx <= 1000 and 0 <= gy <= 1000:
                    bits.append(f"{kind} '{name}' @{gx},{gy}")
            if bits:
                out.append({"type": "text", "text": (
                    "Things Windows reports in this window (kind 'name' @x,y on the grid - exact; click these by "
                    "position when they match what you need): " + "; ".join(bits[:70]))})
    except Exception:  # noqa: BLE001
        pass
    if sharp:
        try:
            got = actions.sharp_crop(shot)
            if got:
                img, (gx0, gy0, gx1, gy1) = got
                out.append({"type": "text", "text": f"Close-up round the mouse at full sharpness (grid x={gx0}-{gx1}, "
                                                    f"y={gy0}-{gy1}; same grid numbers):"})
                out.append(_image_block_pil(img))
        except Exception:  # noqa: BLE001
            pass
    return out


def _screen_change(a, b):
    """How much the screen changed between two screenshots: (fraction 0..1, box on the 0-1000 grid or None).
    The grid lines and the mouse ring are ignored (they're drawn by Tin, not the app)."""
    try:
        import numpy as np

        W, H = 200, 112

        def small(s):
            return np.asarray(s.image.convert("L").resize((W, H)), dtype=np.int16)
        d = np.abs(small(a) - small(b)) > 22
        for s_ in (a, b):
            m = getattr(s_, "mouse_img", None)
            if m:
                cx, cy = int(m[0] / s_.image.width * W), int(m[1] / s_.image.height * H)
                d[max(0, cy - 4):cy + 5, max(0, cx - 4):cx + 5] = False
        frac = float(d.mean())
        if frac <= 0:
            return 0.0, None
        ys, xs = np.nonzero(d)
        box = (int(xs.min() / W * 1000), int(ys.min() / H * 1000), int((xs.max() + 1) / W * 1000),
               int((ys.max() + 1) / H * 1000))
        return frac, box
    except Exception:  # noqa: BLE001
        return 1.0, None


def _step_sig(name, inp):
    """What a step does, roughly - to notice the same step being done again and again."""
    keyish = []
    for k in ("target", "text", "keys", "key", "app", "url", "query", "button"):
        if inp.get(k):
            keyish.append(f"{k}={str(inp[k]).strip().lower()[:40]}")
    for k in ("x", "y"):
        if isinstance(inp.get(k), (int, float)):
            keyish.append(f"{k}~{int(inp[k]) // 30}")
    return name + "(" + ",".join(keyish) + ")"


def _step_label(name, inp):
    bits = [str(inp.get(k)) for k in ("target", "text", "keys", "key", "app", "url") if inp.get(k)]
    if not bits and inp.get("x") is not None:
        bits.append(f"x={inp.get('x')}, y={inp.get('y')}")
    return f"{name} {', '.join(bits)[:60]}".strip()


def _prune_images(messages, keep=KEEP_IMAGES):
    """Replace all but the newest `keep` screenshots with a short placeholder."""
    seen = 0

    def walk(lst):
        nonlocal seen
        for i in range(len(lst) - 1, -1, -1):
            b = lst[i]
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                walk(b["content"])
            elif b.get("type") == "image":
                seen += 1
                if seen > keep:
                    lst[i] = {"type": "text", "text": "[older screenshot removed]"}

    for msg in reversed(messages):
        if isinstance(msg.get("content"), list):
            walk(msg["content"])


class Agent:
    """Runs one request at a time on a background thread."""

    def __init__(self, settings, ui, client_factory=None):
        self.settings = settings
        self.ui = ui
        self._client_factory = client_factory
        self._client = None
        self._client_key = None
        self.stop_event = threading.Event()
        self._extra_image = None
        self.busy = False
        self._acted = False
        self.history = []  # text-only memory of the last few exchanges

    # ---- public ----
    def ask(self, text):
        if self.busy:
            # a new question replaces the old one: stop it quietly, then start this one
            self._replaced = True
            self.stop_event.set()

            def later():
                end = time.time() + 8
                while self.busy and time.time() < end:
                    time.sleep(0.05)
                self._replaced = False
                self.ask(text)

            threading.Thread(target=later, daemon=True).start()
            return
        self.stop_event.clear()
        self._quiet_stop = False
        self.busy = True
        threading.Thread(target=self._run_safe, args=(text,), daemon=True).start()

    def stop(self):
        self.stop_event.set()

    def quick_text(self, instruction, text, done):
        """One quick text-only job (rewrite, translate, summarise...). done(result_or_None, error_or_None)."""
        def work():
            try:
                resp = self.client().messages.create(
                    model=self.settings.active_model, max_tokens=1200,
                    system=("You transform text for the user. Reply with ONLY the resulting text - no intro, no "
                            "quotes, no explanation - unless the instruction asks for an explanation."),
                    messages=[{"role": "user", "content": f"{instruction}\n\nText:\n\"\"\"\n{text[:12000]}\n\"\"\""}])
                out = "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "")
                              for b in resp.content).strip()
                done(out or None, None)
            except Exception as e:  # noqa: BLE001
                done(None, friendly_error(e))

        threading.Thread(target=work, daemon=True).start()

    def reset(self):
        self.history = []

    # ---- internals ----
    def client(self):
        provider = self.settings["provider"]
        key = self.settings.active_key
        if not key:
            raise RuntimeError("NO_KEY")
        if provider != "anthropic" and not self.settings.active_model:
            raise RuntimeError("NO_MODEL")
        sig = (provider, key, self.settings["cf_account"])
        if self._client is None or self._client_key != sig:
            if self._client_factory:
                self._client = self._client_factory(key)
            elif provider != "anthropic":
                import providers

                fallbacks = []
                if provider in ("gemini", "groq"):
                    try:
                        self.available_models = [m for m, _ in providers.fetch_models(provider, key)]
                        fallbacks = self.available_models[:5]
                    except Exception:  # noqa: BLE001
                        fallbacks = []
                self._client = providers.make_client(provider, key, self.settings["cf_account"], fallbacks=fallbacks)
                self._client = self._with_backups(provider, self._client)
            else:
                import anthropic

                self._client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=90)
            self._client_key = sig
        return self._client

    def _with_backups(self, provider, primary):
        """If other AI services also have a key, use them when the main one is busy or out of quota."""
        import providers

        backups = []
        # Backups that can see the screen. (Cloudflare left out: its free daily allowance runs out quickly and
        # its errors only add delay. Groq is used separately, as the fast first try.)
        for other in ("gemini", "mistral", "openrouter"):
            if other == provider:
                continue
            try:
                k, m = self.settings.key_for(other), self.settings.model_for(other)
                if not k or not m:
                    continue
                if other == "cloudflare" and not self.settings["cf_account"]:
                    continue
                backups.append((other, providers.make_client(other, k, self.settings["cf_account"],
                                                              timeout=60), m))
            except Exception:  # noqa: BLE001
                continue
        if not backups:
            return primary
        return providers.BackupClient(primary, backups, on_switch=lambda n: self.ui.log(f"→ switched to backup AI ({n})"))

    # ---------- fast brain: Groq, for anything that doesn't need to see the screen ----------
    SCREEN_WORDS = re.compile(r"\b(this|that|these|those|here|screen|click|press|type|scroll|button|window|tab|page|"
                              r"see|look|read|on my|in my|select|fill|form|close|minimi[sz]e|maximi[sz]e|"
                              r"what'?s open|which app|error|highlighted|cursor|mouse|zoom|circle|point|next|your turn|now what|"
                              r"what now|again|done)\b", re.I)
    # Writing INTO an app or field on screen (needs typing), as opposed to just composing text to speak.
    WRITE_TARGET = re.compile(
        r"\b(?:on|in|into|to|onto)\s+(?:the\s+|my\s+)?"
        r"(?:word|notepad|wordpad|docs?|document|the page|field|textbox|text ?box|search ?bar|address ?bar)\b"
        r"|word\.com|docs\.google|\bgoogle\s+docs?\b"
        r"|\b(?:open|launch|go to)\s+(?:word|notepad|wordpad|google\s+docs?)\b"
        r"|\bwrite\s+(?:it|this|that|them|these|here|down|my|your|the|some|a note|notes)\b"
        r"|\b(?:paste|insert|jot\s+down)\b"
        r"|\bfill\s+(?:it|in|out|the)\b"
        r"|\benter\s+(?:it|this|that)\b", re.I)

    IN_APP = re.compile(
        r"\b(on|in|into|using|with|inside|via)\s+(this|the|that|my)\s+(website|web ?site|site|web ?page|page|app|"
        r"application|program|software|editor|canvas|tab|window|tool)\b|\b(in|using|with|inside|on|into)\s+(blender|"
        r"paint|ms paint|photoshop|figma|canva|excel|word|powerpoint|tinkercad|sketchup|krita|gimp|illustrator|"
        r"autocad|fusion|onshape|scratch|minecraft|roblox)\b|\b(here|on (the|my) screen)\b.*\b(make|create|build|model)\b",
        re.I)

    def _in_app(self, text):
        """'Make a vase on this website', 'model it in Blender': do it IN that app, not on Tin's whiteboard."""
        return bool(self.IN_APP.search(text or "")) and "The user highlighted this text" not in (text or "")

    def _fast_brain_ok(self, text):
        if self._groq_resting():
            return False
        if self._in_app(text):
            return False  # needs the screen and real clicks
        try:
            if self._client_factory or not self.settings["fast_brain"] or not self.settings.key_for("groq"):
                return False
        except Exception:  # noqa: BLE001
            return False
        if "The user highlighted this text on screen" in text:
            return True  # the text is included, no picture needed
        return not (self.SCREEN_WORDS.search(text) or self.WRITE_TARGET.search(text))

    # ---------- fast eyes: Groq's Qwen vision models, for requests that need the screen ----------
    # Groq's free tier allows only ~8K tokens a minute per model, so these requests carry just the tools for
    # seeing and acting (about 3K tokens with the screenshot instead of 7K). When Groq's limit is reached, the
    # same request goes to your main AI (Gemini...) by itself.
    EYES_TOOLS = {"click", "type_text", "press_keys", "scroll", "open", "point_at", "look", "zoom", "wait",
                  "draw", "clear_drawings", "switch_window"}

    def _groq_failed(self, e):
        """Groq said no (free limit, a model it doesn't have...): leave it alone for a minute, so the next
        requests go straight to the main AI instead of wasting several tries first."""
        msg = str(e).lower()
        if "413" in msg[:40] or "too large" in msg:
            # a screen picture is bigger than Groq's whole free allowance a minute: it can never work, so stop
            # trying the fast eyes until Tin restarts (each try only added a delay before the main AI)
            self._groq_eyes_off = True
            try:  # remember it across restarts: Groq's free plan can never take a screenshot this size
                import config as _cfg

                open(os.path.join(_cfg.APP_DIR, "groq_eyes_off"), "w").close()
            except Exception:  # noqa: BLE001
                pass
        rest = 180 if ("429" in msg[:40] or "rate limit" in msg) else 60
        self._groq_rest_until = time.time() + rest

    def _groq_resting(self):
        return time.time() < getattr(self, "_groq_rest_until", 0)

    def _fast_eyes_ok(self):
        if self._groq_resting() or getattr(self, "_groq_eyes_off", False):
            return False
        try:
            import config as _cfg

            if os.path.exists(os.path.join(_cfg.APP_DIR, "groq_eyes_off")):
                self._groq_eyes_off = True
                return False
        except Exception:  # noqa: BLE001
            pass
        try:
            return (not self._client_factory and bool(self.settings["fast_brain"])
                    and bool(self.settings.key_for("groq")) and self.settings["provider"] not in ("groq", "ollama"))
        except Exception:  # noqa: BLE001
            return False

    def _eyes_client(self):
        import providers

        sig = (self.settings.key_for("groq"), self.settings["provider"], self.settings.active_model)
        if getattr(self, "_eyes", None) is None or self._eyes_sig != sig:
            groq = providers.make_client("groq", self.settings.key_for("groq"), timeout=40,
                                         fallbacks=providers.GROQ_VISION[1:])
            groq.extra = {"reasoning_effort": "none"}  # answer straight away
            main = self.client()
            self._eyes = providers.BackupClient(groq, [(self.settings["provider"], main, self.settings.active_model)],
                                                on_switch=lambda n: None, any_error=True,
                                                on_fail=self._groq_failed)
            self._eyes_sig = sig
        return self._eyes

    def _fast_client(self):
        import providers

        if getattr(self, "_fast", None) is None:
            self._fast = providers.make_client("groq", self.settings.key_for("groq"), timeout=40,
                                               fallbacks=["openai/gpt-oss-20b"])
            self._fast.extra = {"reasoning_effort": "low"}
        return self._fast

    # ---------- general questions: straight answers, with a Google search for anything current ----------
    _ASKS = re.compile(r"^\W*(?:(?:hey|ok(?:ay)?|so|tin)[,\s]+)*(what|what'?s|whats|who|who'?s|when|where|why|how|which|"
                       r"is|are|was|were|can|could|should|would|will|do|does|did|explain|tell me|define|meaning of|"
                       r"give me|compare|difference|i want to know|any idea|ايه|إيه|مين|ليه|ازاي|إزاي|امتى|إمتى|فين|"
                       r"هل|كام|اشرح|يعني ايه|عرفني|قولي)\b", re.I)
    _DOES = re.compile(r"\b(open|launch|start|close|click|type|write (it|this|in|on|into)|send|delete|set|remind|timer|"
                       r"alarm|play|pause|note|save|remember|forget|draw|sketch|whiteboard|board|diagram|show me on|"
                       r"move|rename|find (my|the) file|turn (on|off)|volume|brightness|screenshot|translate (this|that)|"
                       r"pdf|report|dashboard|build|make (me )?(a|an)|create|research|in the background|prompt|"
                       r"routine|schedule|every (day|morning|monday|week)|organi[sz]e|"
                       r"افتح|اقفل|شغل|ارسم|فكرني|احفظ|ابعت)\b", re.I)

    def _general_question(self, text):
        """A question to just answer (not about the screen, not a job for Tin's tools)."""
        if "The user highlighted this text on screen" in text or len(text) > 600:
            return False
        if not self.settings.key_for("gemini"):
            return False
        return bool(self._ASKS.search(text)) and not self._DOES.search(text) and not self.SCREEN_WORDS.search(text)

    def _answer_with_search(self, text):
        """Gemini with Google Search: a short, current, spoken-style answer. False = couldn't (try other ways)."""
        import httpx

        key = self.settings.key_for("gemini")
        models = [m for m in dict.fromkeys([self.settings.model_for("gemini"), "gemini-3.8-flash", "gemini-3.5-flash",
                                            "gemini-2.5-flash"]) if m]
        sys_text = (system_prompt(self.settings["personality"]).split("\n\nHow to behave")[0] +
                    getattr(self, "app_note", "") +
                    "\nAnswer the user's question directly and correctly. Use Google Search for anything that could "
                    "have changed (news, prices, scores, people's current roles, opening hours, dates, weather). "
                    "Keep it short and natural to listen to: 1-4 sentences unless they ask for detail; no links, no "
                    "markdown tables. Today is " + time.strftime("%A %d %B %Y") + "; the user is in Cairo, Egypt. "
                    "Answer in the user's language.")
        contents = []
        for m in self.history[-6:]:
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                contents.append({"role": "user" if m["role"] == "user" else "model", "parts": [{"text": c[:2000]}]})
        contents.append({"role": "user", "parts": [{"text": text}]})
        self.ui.state("thinking")
        for model in models[:3]:
            self._check_stop()
            body = {"system_instruction": {"parts": [{"text": sys_text}]}, "contents": contents,
                    "tools": [{"google_search": {}}], "generationConfig": {"temperature": 0.4, "maxOutputTokens": 900}}
            try:
                import net

                t_ask = time.time()
                r = net.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                             headers={"x-goog-api-key": key}, json=body, timeout=httpx.Timeout(25, connect=8))
                log.info("search answer %s: %s in %.1fs", model, r.status_code, time.time() - t_ask)
            except httpx.HTTPError:
                continue
            if r.status_code != 200:
                continue
            cand = (r.json().get("candidates") or [{}])[0]
            parts = (cand.get("content") or {}).get("parts") or []
            out = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
            if not out:
                continue
            out = re.sub(r"\[\d+(?:,\s*\d+)*\]", "", out).strip()  # (citation markers)
            self._check_stop()
            self.ui.say(out, final=True)
            self.history = (self.history + [{"role": "user", "content": text},
                                            {"role": "assistant", "content": out}])[-12:]
            return True
        return False

    def _run_fast(self, text):
        """Answer/draw/do built-in jobs without a screenshot, on Groq's very fast servers. False = not possible."""
        client = self._fast_client()
        self.ui.state("thinking")
        all_fast = [t for t in TOOLS if t["name"] in FAST_TOOLS]
        tools = [t for t in pick_tools(text, all_fast) if t["name"] != "more_tools"] + [MORE_TOOLS]
        system = system_prompt(self.settings["personality"]) + getattr(self, "app_note", "") + \
            getattr(self, "_xp_ctx", "") + (
            "\n\nNOTE: in this request you can NOT see the screen and can't click or type. If the request really "
            "needs the screen, call the tool needs_screen and nothing else.")
        tools = tools + [{"name": "needs_screen", "description": "Say that this request needs a look at the screen.",
                          "input_schema": {"type": "object", "properties": {}}}]
        messages = list(self.history) + [{"role": "user", "content": text}]
        final_text = ""
        acted = False
        for _step in range(6):
            self._check_stop()
            resp = client.messages.create(model="openai/gpt-oss-120b", max_tokens=6000, system=system,
                                          tools=tools, messages=messages)
            self._check_stop()
            content = [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else b for b in resp.content]
            uses = [b for b in content if b.get("type") == "tool_use"]
            texts = [b["text"] for b in content if b.get("type") == "text" and b.get("text", "").strip()]
            if any(u["name"] == "needs_screen" for u in uses):
                return False
            if any(u["name"] == "more_tools" for u in uses):
                full = [compact_tool(t) for t in all_fast]
                tools = full + [tools[-1]] if tools[-1]["name"] == "needs_screen" else full
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": u["id"], "content": [{"type": "text", "text": (
                        "All tools are available now - carry on." if u["name"] == "more_tools"
                        else "Not done - call this again now that all tools are available.")}]} for u in uses]})
                continue
            if not uses:
                final_text = self._honest("\n".join(texts).strip() or "Done.", acted)
                break
            acted = True
            speech = " ".join(str((u.get("input") or {}).get("speech", "")).strip() for u in uses).strip()
            if all(u["name"] in DISPLAY_ONLY for u in uses) and (texts or speech):
                final_text = "\n".join(texts).strip() or speech
                self._last_final = final_text
                self.ui.say(final_text, final=True)
                for u in uses:
                    self._do(u["name"], u.get("input") or {}, None)
                self.history = (self.history + [{"role": "user", "content": text},
                                                {"role": "assistant", "content": final_text}])[-12:]
                return True
            messages.append({"role": "assistant", "content": content})
            results = []
            for u in uses:
                r, _ = self._do(u["name"], u.get("input") or {}, None)
                results.append({"type": "tool_result", "tool_use_id": u["id"], "content": [{"type": "text", "text": r}]})
            messages.append({"role": "user", "content": results})
            self.ui.state("thinking")
        self._last_final = final_text
        self.ui.say(final_text or "Done.", final=True)
        self.history = (self.history + [{"role": "user", "content": text},
                                        {"role": "assistant", "content": final_text}])[-12:]
        return True

    def prewarm(self):
        """Open the connections to the AI services ahead of time (called when you press the talk key),
        so the first request doesn't wait for the secure connection to be set up."""
        if time.time() - getattr(self, "_warmed", 0) < 45 or self.busy:
            return
        self._warmed = time.time()
        if self.settings["provider"] == "ollama":
            import providers

            # load the offline model into memory now; Ollama frees it again after 15 quiet minutes
            threading.Thread(target=providers.ollama_warm, args=(self.settings.model_for("ollama"),),
                             daemon=True).start()
            return

        def work():
            for get in (lambda: self.client(), lambda: self._fast_client() if self.settings.key_for("groq") else None):
                try:
                    c = get()
                    c = getattr(c, "primary", c)
                    http, base = getattr(c, "http", None), getattr(c, "base", None)
                    if http is not None and base:
                        http.get(f"{base}/models", timeout=6)
                except Exception:  # noqa: BLE001
                    pass

        threading.Thread(target=work, daemon=True).start()

    CLAIM = re.compile(r"\b(done|here'?s?|drawn|updated|changed|improved|created|made|added|fixed|opened|"
                       r"set it|sorted|finished|complete[d]?|there you go|all set)\b", re.I)

    def _honest(self, final_text, acted):
        """If Tin claims it did something but used no tools, say so instead of a false 'done'."""
        if acted or not final_text:
            return final_text
        if self.CLAIM.search(final_text) and len(final_text) < 140:
            return ("I couldn't actually make that change - I'm not sure what to do. Tell me more specifically "
                    "(for example 'on the whiteboard, make the tank bigger with a longer barrel').")
        return final_text

    def _remember_working_model(self):
        """If the chosen model wasn't available and another one answered, save that one in Settings."""
        try:
            c = self._client
            prim = getattr(c, "primary", c)
            st = getattr(prim, "sticky", None)
            prov = self.settings["provider"]
            if st and prov in ("gemini", "groq") and st != self.settings.model_for(prov):
                self.settings.set_model_for(prov, st)
                self.settings.save()
                self.ui.log(f"→ switched to the model that works: {st}")
        except Exception:  # noqa: BLE001
            pass

    def _check_stop(self):
        if self.stop_event.is_set():
            raise Stopped()
        if time.time() > getattr(self, "_deadline", float("inf")):
            raise TimedOut()

    # ---------- you switched window / tab while Tin was working ----------
    PAUSE_WAIT_S = 30.0

    def _focus_guard(self, shot):
        """Before a click or key press: is the window (and tab) Tin was looking at still in front?
        - one of Tin's own pop-ups in front -> put your window back first
        - a window Tin itself just opened (dialog, menu...) -> fine, carry on there
        - YOU switched -> pause (say so), wait up to 30 s for you to come back, never click into the wrong place.
        Returns None to go ahead, or (message for the AI, fresh screenshot)."""
        want = getattr(shot, "fg", 0)
        if not want:
            return None
        cur = winutil.foreground_window()
        title = winutil.window_title(cur)
        if cur == want and title == getattr(shot, "fg_title", ""):
            return None
        if winutil.window_pid(cur) == os.getpid():  # Tin's own bubble/bar took focus: give it back
            winutil.focus_window(want)
            time.sleep(0.15)
            if winutil.foreground_window() == want:
                return None
            cur, title = winutil.foreground_window(), winutil.window_title(winutil.foreground_window())
        if time.time() - getattr(self, "_last_act_t", 0) < 2.5:
            shot.fg, shot.fg_title = cur, title  # Tin's last step opened/changed this - that's expected
            return None
        if cur == want:  # same window, different tab/page: just look again (no pause needed)
            return ("NOT done: the user switched tabs/pages while you worked, so the screen changed. Here is the "
                    "screen now - look at it, then redo this step in the right place.", actions.capture())
        # you moved away: pause instead of clicking into whatever is in front now
        self.ui.state("waiting")
        self.ui.say("Paused - you switched windows. Go back and I'll carry on.", final=False)
        asked, back = time.time(), False
        while time.time() - asked < self.PAUSE_WAIT_S:
            if self.stop_event.is_set():  # (the time limit is paused while you're away - only Stop counts)
                raise Stopped()
            time.sleep(0.3)
            if winutil.foreground_window() == want:
                back = True
                break
        if hasattr(self, "_deadline"):
            self._deadline += time.time() - asked  # waiting for you doesn't use up Tin's time
        if not back:
            self.ui.say("I stopped because you switched windows. Ask me again when you're ready.", final=True)
            self._quiet_stop = True  # (no extra "Okay, I stopped.")
            raise Stopped()
        self.ui.state("thinking")
        time.sleep(0.3)
        fresh = actions.capture()
        if winutil.window_title(want) == getattr(shot, "fg_title", ""):
            return None  # same window and tab as before: carry on with this step
        return ("NOT done: the user switched tabs/pages while you worked, so the screen changed. Here is the screen "
                "now - look at it, then redo this step in the right place.", fresh)

    def _sleep(self, secs):
        end = time.time() + secs
        while time.time() < end:
            self._check_stop()
            time.sleep(0.05)

    def review_board(self, request, spec, img):
        """Look at a board Tin just drew (the picture + its description) once, like checking your work. Returns a
        corrected board if something is clearly wrong, else None. One extra request, only for 3D/complex boards."""
        import json

        tool = next((t for t in TOOLS if t["name"] == "whiteboard"), None)
        if tool is None:
            return None
        client = self.client()
        model = self.settings.active_model
        clean = {k: v for k, v in spec.items() if not str(k).startswith("_")}
        content = [
            {"type": "text", "text": (
                f"The user asked: {request[:600]}\n\nYou drew this board (JSON): "
                f"{json.dumps(clean, ensure_ascii=False)[:6000]}\n\nThe picture of it is attached. Check it like a "
                "careful artist: is it what they asked for? Are the right objects there, the right parts, sensible "
                "sizes and positions (nothing floating, overlapping wrongly, cut off or missing; a 'two storey house' "
                "is ONE house with floors:2; a taller chimney uses edits on that part)? If it's clearly wrong, call "
                "whiteboard ONCE with the complete corrected board (keep what was right). If it's fine or only a "
                "little off, just reply OK.")},
            _image_block_pil(img),
        ]
        resp = client.messages.create(model=model, max_tokens=4000, system=(
            "You check and fix drawings on Tin's whiteboard. Be strict about clear mistakes, relaxed about style."),
            tools=[tool], messages=[{"role": "user", "content": content}])
        blocks = [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else b for b in resp.content]
        for b in blocks:
            if b.get("type") == "tool_use" and b.get("name") == "whiteboard":
                inp = b.get("input") or {}
                fixed = {"title": inp.get("title", spec.get("title", "")), "elements": inp.get("elements") or []}
                for k in ("controls", "animate", "loop", "quiz", "card_titles", "vars"):
                    if inp.get(k) not in (None, "", []):
                        fixed[k] = inp[k]
                if fixed["elements"]:
                    return fixed
        return None

    def _offline_fallback_ok(self, e):
        """The online AI failed in a way the offline brain can cover (no internet, limit hit, busy)."""
        if self._acted or self._client_factory or self.settings["provider"] == "ollama":
            return False
        if not self.settings.model_for("ollama"):
            return False
        import providers

        if not providers.ollama_running():
            return False  # (Ollama isn't installed/running any more: show the real problem instead)
        return providers._is_overload(e) or "offline" in friendly_error(e).lower()

    # ---------- choosing the brain for each step, and learning how each one does ----------
    SMART = {"gemini": ["gemini-3.5-flash", "gemini-3.8-flash"]}  # stronger models for screen tasks (free plans)

    def _smart_model(self, model):
        """For screen tasks use a stronger model than the everyday one - unless it's been failing lately."""
        import experience

        prov = self.settings["provider"]
        if model != self.settings.active_model or not self.settings.get("smart_brain", True):
            return model
        slow = getattr(self, "_slow_until", {})
        for m in self.SMART.get(prov, []):
            if m != model and experience.model_ok(m) and time.time() > slow.get(m, 0):
                return m
        return model

    def _ask_model(self, client, model, fixed, kw):
        """One AI call: the smart model first (if any), then the everyday one; a short retry when servers are
        busy. Every call's result and time is remembered, so failing models are skipped for a while."""
        import experience
        import providers

        tries = [model] if fixed else list(dict.fromkeys([self._smart_model(model), model]))
        last = None
        for i, m in enumerate(tries):
            for attempt in range(2):
                t0 = time.time()
                try:
                    r = client.messages.create(model=m, **kw)
                    took = time.time() - t0
                    experience.model_result(m, True, took)
                    if took > 10 and m != model:  # the "smart" model is crawling today: use the everyday one
                        self.__dict__.setdefault("_slow_until", {})[m] = time.time() + 15 * 60
                    return r, m
                except Exception as e:  # noqa: BLE001
                    experience.model_result(m, False, time.time() - t0)
                    last = e
                    if not providers._is_overload(e):
                        raise
                    self._check_stop()
                    if attempt == 0 and i == len(tries) - 1 and "503" in str(e)[:12]:
                        self._sleep(1.5)  # "high demand": one quick retry of the same model
                        continue
                    break
        raise last

    def _learned(self, text):
        """(app in front, what Tin learned that fits this request)."""
        try:
            import experience
            import learn

            fg = learn.foreground()
            app = fg[1] if fg else ""
            return app, experience.context(text, app)
        except Exception:  # noqa: BLE001
            return "", ""

    def _lesson_ai(self, prompt):
        """A tiny background AI call that writes a lesson (fast Groq if there's a key, else the main brain)."""
        try:
            groq = bool(self.settings.key_for("groq"))
            client = self._fast_client() if groq else self.client()
            model = "openai/gpt-oss-20b" if groq else self.settings.active_model
            r = client.messages.create(model=model, max_tokens=120, messages=[{"role": "user", "content": prompt}])
            return "".join(b.get("text", "") if isinstance(b, dict) else getattr(b, "text", "") for b in r.content)
        except Exception:  # noqa: BLE001
            return ""

    def _run_safe(self, text):
        self._deadline = time.time() + COMMAND_LIMIT_S
        self._acted = False
        self._last_final = ""
        outcome = "ok"
        try:
            import experience

            app, self._xp_ctx = self._learned(text)
            experience.start(text, app)
        except Exception:  # noqa: BLE001
            self._xp_ctx = ""
        try:
            try:
                self._run(text)
            except (Stopped, TimedOut):
                raise
            except Exception as e:  # noqa: BLE001
                if not self._offline_fallback_ok(e):
                    raise
                import providers

                self.ui.log("→ online AI unavailable - using the offline brain")
                self._run(text, client=providers.make_client("ollama", "local"),
                          model=self.settings.model_for("ollama"))
        except TimedOut:
            outcome = "timeout"
            self.ui.say("That took too long, so I stopped. Try again, or ask in smaller steps.", final=True)
        except Stopped:
            outcome = "stopped"
            if not getattr(self, "_replaced", False) and not getattr(self, "_quiet_stop", False):
                self.ui.say("Okay, I stopped.", final=True)
        except Exception as e:  # noqa: BLE001
            outcome = "fail"
            self.ui.error(friendly_error(e))
        finally:
            self.busy = False
            self.ui.state("idle")
            try:
                import experience

                experience.finish(outcome, getattr(self, "_last_final", ""), ai=self._lesson_ai)
            except Exception:  # noqa: BLE001
                pass

    def _run(self, text, client=None, model=None):
        game = is_game(text)
        if game:
            text = GAME_NOTE + text
            self._deadline = time.time() + GAME_MINUTES * 60 + 90  # a game is allowed to take a while
        local = client is not None or (self.settings["provider"] == "ollama" and not self._client_factory)
        if local:
            # Offline brain on this PC: quick small questions first, the full screen-seeing loop only if needed.
            import offline_brain

            try:
                if offline_brain.run(self, text):
                    return
            except Stopped:
                raise
            except Exception as e:  # noqa: BLE001
                if "OLLAMA_DOWN" in str(e) or self._acted:
                    raise
        elif not game and self._general_question(text):
            # a plain question (facts, how-to, advice, news...): answer it straight, with Google for anything current
            try:
                if self._answer_with_search(text):
                    return
            except Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass  # (try the other ways below)
        if not local and not game and self._fast_brain_ok(text):
            try:
                if self._run_fast(text):
                    return
            except Stopped:
                raise
            except Exception as e:  # noqa: BLE001
                self._groq_failed(e)  # fall back to the normal brain below (and skip Groq for a minute)
        tools = pick_tools(text, TOOLS) if not local else TOOLS
        if game:  # the hands and eyes a game needs - nothing else (smaller requests, more moves per minute)
            tools = [compact_tool(t) for t in TOOLS if t["name"] in CORE_TOOLS | {"drag", "hold_keys"}]
        eyes = False
        if client is None and not local and not game and self._fast_eyes_ok():
            import providers

            eyes = True

            try:
                client, model = self._eyes_client(), providers.GROQ_VISION[0]
                want = set(self.EYES_TOOLS)
                if re.search(r"\b(draw|sketch|whiteboard|board|diagram|explain|teach|show me|3d|chart|graph|"
                             r"illustrat\w*|solve|homework|question|problem|equation|quiz|ارسم|رسم|اشرح|حل|السؤال)\b", text, re.I):
                    want.add("whiteboard")  # asked for a drawing: include the whiteboard (bigger request)
                tools = [t for t in TOOLS if t["name"] in want]
            except Exception:  # noqa: BLE001
                client, model, tools = None, None, pick_tools(text, TOOLS)
        if self._in_app(text):  # do it in the app on screen: no whiteboard to fall back on
            tools = [t for t in tools if t["name"] not in ("whiteboard", "draw")]
            text = text + ("\n\n(Do this INSIDE the app/website on the screen with real clicks, drags and keys - "
                           "NOT on Tin's whiteboard. Plan the steps for that app, do one step at a time and check the "
                           "screen after each; when the result is there, say it's done.)")
        client = client or self.client()
        model = model or self.settings.active_model
        self.ui.state("thinking")
        old_w = actions.MAX_W
        if local:
            actions.MAX_W = 896  # a smaller screenshot is much quicker for a model on this PC to read
        try:
            shot = actions.capture()
        finally:
            actions.MAX_W = old_w
        w, h = shot.size
        if "The user highlighted this text on screen" in text:
            # Explaining highlighted text doesn't need a picture of the screen - much faster.
            first = [{"type": "text", "text": text}]
        else:
            mx, my = shot.to_grid(*winutil.cursor_pos())
            note = (f"(Screen picture with a 0-1000 position grid; pink lines every 100. "
                    f"The user's mouse is at x={mx}, y={my}, the pink circle.)")
            first = [_image_block(shot)] + _screen_extras(shot, sharp=not eyes and not local) + [
                {"type": "text", "text": f"{note}\n\n{text}"}]
        messages = list(self.history) + [{"role": "user", "content": first}]
        final_text = ""
        acted = False
        self._zooms = 0
        done_log = []   # what was done so far (the AI only sees the newest screenshots, so it forgets)
        sigs = []       # to notice the same step being repeated
        game_t0, nudges, last_call = time.time(), 0, 0.0
        for _step in range(GAME_STEPS if game else MAX_STEPS):
            self._check_stop()
            if game:
                if time.time() - game_t0 > GAME_MINUTES * 60:
                    final_text = f"I've been playing for {GAME_MINUTES} minutes, so I stopped here. Say 'keep playing' to go on."
                    break
                # pace the moves: the free AI plans allow only so many requests a minute
                self._sleep(max(0.0, 3.0 - (time.time() - last_call)))
                last_call = time.time()
            if eyes and self._groq_resting():
                # Groq refused (free limit / request too big): use the main AI for the rest of this request,
                # instead of trying Groq first again on every step.
                eyes, client, model = False, self.client(), self.settings.active_model
            # Groq's free tier can't take several pictures in one request (413 "too large"): send only the newest
            _prune_images(messages, keep=2 if eyes else KEEP_IMAGES)
            resp, model = self._ask_model(client, model, eyes or local, dict(
                max_tokens=800,
                system=system_prompt(self.settings["personality"]) + getattr(self, "app_note", "")
                + getattr(self, "_xp_ctx", ""),
                tools=tools,
                messages=messages,
            ))
            self._check_stop()
            self._remember_working_model()
            assistant_content = [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else b for b in resp.content]
            messages.append({"role": "assistant", "content": assistant_content})

            texts = [b["text"] for b in assistant_content if b.get("type") == "text" and b.get("text", "").strip()]
            tool_uses = [b for b in assistant_content if b.get("type") == "tool_use"]

            if any(tu["name"] == "more_tools" for tu in tool_uses):
                tools = [compact_tool(t) for t in TOOLS
                         if not (self._in_app(text) and t["name"] in ("whiteboard", "draw"))]
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": tu["id"], "content": [{"type": "text", "text": (
                        "All of Tin's tools are available now - carry on." if tu["name"] == "more_tools"
                        else "Not done - call this again now that all tools are available.")}]}
                    for tu in tool_uses]})
                continue

            if not tool_uses:
                said = "\n".join(texts).strip()
                if game and "GAME OVER" not in said.upper() and nudges < 60 and \
                        not re.search(r"can'?t keep up|real-?time|too fast|quick reflexes|game controls on", said, re.I):
                    # it stopped mid-game (waiting for the opponent, or thought one move was the job): keep playing
                    nudges += 1
                    if said:
                        self.ui.say(said, final=False)
                    self._sleep(1.5)
                    shot = actions.capture()
                    messages.append({"role": "user", "content": [
                        {"type": "text", "text": "Keep playing: here is the screen now. If it's your turn make your "
                                                 "next move; if the opponent is still thinking, call wait. Reply "
                                                 "'GAME OVER: ...' only when the game has really ended."},
                        _image_block(shot)]})
                    continue
                if game:
                    said = re.sub(r"(?i)^\s*game over\s*:\s*", "", said).strip()
                final_text = self._honest(said or "Done.", acted)
                break
            acted = True
            speech = " ".join(str((tu.get("input") or {}).get("speech", "")).strip() for tu in tool_uses).strip()
            if all(tu["name"] in DISPLAY_ONLY for tu in tool_uses) and (texts or speech):
                # Showing/drawing only: say the explanation straight away, no extra trip to the AI (much faster).
                final_text = "\n".join(texts).strip() or speech
                self._last_final = final_text
                self.ui.say(final_text, final=True)
                for tu in tool_uses:
                    self._do(tu["name"], tu.get("input") or {}, shot)
                self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": final_text}]
                self.history = self.history[-12:]
                return
            if texts:
                self.ui.say("\n".join(texts), final=False)

            results = []
            for tu in tool_uses:
                self._check_stop()
                self._extra_image = None
                result_text, new_shot = self._do(tu["name"], tu.get("input") or {}, shot)
                if new_shot is not None:
                    shot = new_shot
                content = [{"type": "text", "text": result_text}]
                if self._extra_image is not None:
                    content.append(_image_block_pil(self._extra_image))
                results.append({"type": "tool_result", "tool_use_id": tu["id"], "content": content})
            # Attach one fresh screenshot to the last result so the AI sees what changed - and say plainly whether
            # anything changed, what was done so far, and when a step is being repeated (so it doesn't loop).
            if any(tu["name"] not in NO_SCREENSHOT for tu in tool_uses):
                before = shot
                time.sleep(0.35)
                shot = actions.capture()
                frac, box = _screen_change(before, shot)
                if frac < 0.0012:  # nothing moved: try once more a moment later (menus/animations can be slow)
                    time.sleep(0.5)
                    shot = actions.capture()
                    frac, box = _screen_change(before, shot)
                changed = frac >= 0.0012
                notes = []
                acts = [tu for tu in tool_uses if tu["name"] not in NO_SCREENSHOT]
                for tu in acts:
                    sig = _step_sig(tu["name"], tu.get("input") or {})
                    reps = sigs[-10:].count(sig)
                    sigs.append(sig)
                    done_log.append(f"{_step_label(tu['name'], tu.get('input') or {})} -> "
                                    f"{'screen changed' if changed else 'NO visible change'}")
                    try:
                        import experience

                        experience.step(_step_label(tu["name"], tu.get("input") or {}), changed, reps >= 1)
                    except Exception:  # noqa: BLE001
                        pass
                    if reps >= 2:
                        notes.append(f"STOP REPEATING: you've now done '{_step_label(tu['name'], tu.get('input') or {})}' "
                                     f"{reps + 1} times. Look at the screenshot: if it already worked, go on to the NEXT "
                                     "step (or finish if the goal is reached); if it didn't, use a DIFFERENT way "
                                     "(keyboard shortcut, menu search, zoom in for the exact spot, or ask the user).")
                if changed:
                    pos = f" around x={box[0]}-{box[2]}, y={box[1]}-{box[3]}" if box else ""
                    notes.insert(0, f"The screen changed{pos} ({frac * 100:.1f}% of it). Check it's what you wanted.")
                else:
                    notes.insert(0, "WARNING: the screen did NOT change after this step - it had no visible effect "
                                    "(or a menu opened and closed again). Don't just repeat it the same way.")
                w, h = shot.size
                progress = "\n".join(f"{n + 1}. {d}" for n, d in enumerate(done_log[-12:]))
                results[-1]["content"].append({"type": "text", "text": (
                    " ".join(notes) + f"\nThe user's goal: {text[:300]}\nSteps done so far:\n{progress}\n"
                    + ("You're in the middle of a game: if it has ended reply 'GAME OVER: <result>', otherwise keep "
                       "playing (wait for the opponent if it's their turn). " if game else
                       "Compare the screenshot with the goal. If it's done, stop and say so in one line. ")
                    + f"New screenshot ({w}x{h}):")})
                results[-1]["content"].append(_image_block(shot))
                results[-1]["content"].extend(_screen_extras(shot, sharp=not eyes and not local))
            messages.append({"role": "user", "content": results})
            if game and len(messages) > 24:
                # long game: start the conversation afresh with a short summary (keeps each request small)
                moves = "\n".join(f"- {d}" for d in done_log[-8:])
                messages = list(self.history[-2:]) + [{"role": "user", "content": [
                    {"type": "text", "text": f"{text}\n\n(The game is in progress. Your last moves:\n{moves}\n"
                                             "Here is the screen now - keep playing.)"},
                    _image_block(shot)]}]
            self.ui.state("thinking")
        else:
            final_text = ("I've made a lot of moves, so I stopped to be safe. Say 'keep playing' to go on." if game
                          else "I took a lot of steps and stopped to be safe. Tell me if you want me to keep going.")

        self._last_final = final_text

        self.ui.say(final_text, final=True)
        self.history += [
            {"role": "user", "content": text},
            {"role": "assistant", "content": final_text},
        ]
        self.history = self.history[-12:]

    def _do(self, name, inp, shot):
        """Run one tool. Returns (result_text, new_shot_or_None)."""
        if name == "look":
            return "Here is the screen.", None
        if name == "wait":
            secs = max(0.0, min(float(inp.get("seconds", 1)), 15.0))
            end = time.time() + secs
            while time.time() < end:
                self._check_stop()
                time.sleep(0.1)
            return f"Waited {secs:.1f}s.", None
        if name == "draw":
            import screenfind

            out, notes = [], []
            for sh in (inp.get("shapes") or [])[:12]:
                s2 = dict(sh)
                if "x" in sh or "y" in sh:
                    s2["x"], s2["y"] = shot.to_screen(sh.get("x", 500), sh.get("y", 500))
                if "x2" in sh or "y2" in sh:
                    s2["x2"], s2["y2"] = shot.to_screen(sh.get("x2", sh.get("x", 0)), sh.get("y2", sh.get("y", 0)))
                if "r" in sh:
                    s2["r"] = shot.len_to_screen(sh["r"])
                if s2.get("type") == "sketch":
                    s2 = _sketch_to_screen(sh, shot)
                    if s2:
                        out.append(s2)
                    continue
                if s2.get("type") != "note":
                    try:
                        how = screenfind.refine(s2)  # the real position, from Windows itself
                    except Exception:  # noqa: BLE001
                        how = ""
                    if s2.get("target"):
                        notes.append(f"'{s2['target']}': " + ({"exact": "found exactly", "text": "found the words exactly",
                                                               "near": "found a close match"}.get(how)
                                                              or "not found by name, drawn at your x,y"))
                    if s2.get("type") == "arrow" and s2.get("rect") and "x" not in sh:
                        s2["auto_start"] = True
                if "x" not in s2:
                    if not s2.get("rect"):
                        continue  # nothing to place it by
                    l, t, r, b = s2["rect"]
                    s2["x"], s2["y"] = (l + r) // 2, (t + b) // 2
                out.append(s2)
            self.ui.draw(out)
            return f"Drew {len(out)} shapes." + (" " + "; ".join(notes) + "." if notes else ""), None
        if name == "whiteboard":
            spec = {"title": inp.get("title", ""), "elements": inp.get("elements") or []}
            for k in ("controls", "animate", "loop", "quiz", "card_titles", "vars"):
                if inp.get(k) not in (None, "", []):
                    spec[k] = inp[k]
            self.ui.whiteboard(spec)
            return "The whiteboard is drawing it now. Explain it briefly while it draws.", None
        if name == "zoom":
            self._zooms = getattr(self, "_zooms", 0) + 1
            if self._zooms > 2:
                return ("No more close-ups for this request. To mark something, give its visible text in the draw "
                        "'target' - Tin finds the exact spot itself."), None
            img = actions.zoom(shot, float(inp.get("x", 500)), float(inp.get("y", 500)), inp.get("span"))
            self._extra_image = img
            return ("Close-up below. Its grid lines are labelled with the same 0-1000 screen numbers - read the exact "
                    "x,y of the thing you want from them."), None
        if name == "clear_drawings":
            self.ui.draw([])
            return "Cleared.", None
        if name == "point_at":
            sx, sy = shot.to_screen(inp["x"], inp["y"])
            self.ui.point(sx, sy, inp.get("label", ""))
            return "Pointed.", None

        if name == "pin_note":
            fn = getattr(self.ui, "pin", None)
            if fn:
                fn(inp.get("text", ""))
            return "Pinned on the screen.", None
        if name == "live_translate":
            fn = getattr(self.ui, "live_translate", None)
            if fn:
                fn(bool(inp.get("on", True)), inp.get("language") or "English")
            return "Live translation " + ("started." if inp.get("on", True) else "stopped."), None
        if name in tools_more.NAMES or name in tools_extra.NAMES:
            self._acted = True  # (some of these change things: a retry would do them twice)
        if name in tools_more.NAMES:
            self.ui.log(f"→ {name.replace('_', ' ')}")
            return tools_more.run(name, inp, self.settings), None
        if name in tools_extra.NAMES:
            self.ui.log(f"→ {name.replace('_', ' ')}")
            try:
                out = tools_extra.run(name, inp, self.ui)
            except Exception as e:  # noqa: BLE001
                return f"That failed: {e}", None
            rec = quick_undo.recipe(name, inp)
            if rec:
                quick_undo.UNDO.note(*rec)
            return out, None

        # Everything below changes the PC, so it may need the user's OK.
        desc = describe(name, inp)
        hands_off = bool(getattr(self.ui, "hands_off", lambda: False)())
        mode = "risky" if hands_off else self.settings["approval"]  # hands-off: only risky steps need an OK
        if mode == "every" or is_risky(name, inp):
            if name in ("click", "scroll"):
                sx, sy = shot.to_screen(inp["x"], inp["y"])
                if name == "click":
                    sx, sy, _h = _snap_click(shot, sx, sy, str(inp.get("target") or ""))
                self.ui.point(sx, sy, "")
            self.ui.state("waiting")
            asked = time.time()
            ok = self.ui.confirm(desc)  # blocks until the user answers
            self._deadline = getattr(self, "_deadline", time.time()) + (time.time() - asked)  # your time is free
            self._check_stop()
            if not ok:
                return "The user said NO to this action. Do not retry it; ask what they want instead.", None
        if name in GUARDED:
            stop_here = self._focus_guard(shot)
            if stop_here:
                return stop_here
        self.ui.state("acting")
        self.ui.log(f"→ {desc}")
        actions.GLIDE = 0.55 if hands_off else 0.25
        before_hwnd = winutil.foreground_window()
        self._acted = True
        quick_undo.UNDO.drop()  # this changes the PC: an older "undo" would no longer be right
        self._last_act_t = time.time()
        try:
            if name == "click":
                sx, sy = shot.to_screen(inp["x"], inp["y"])
                sx, sy, snapped = _snap_click(shot, sx, sy, str(inp.get("target") or ""))
                if not hands_off:
                    # Tin flies over to the button first, so you can see what it's about to press
                    self.ui.point(sx, sy, "")
                    self._sleep(0.35)
                before = actions.screen_signature(sx, sy)
                actions.click(sx, sy, inp.get("button", "left"), bool(inp.get("double")))
                self._sleep(0.55)
                if not actions.changed(before, actions.screen_signature(sx, sy)):
                    return ("Clicked, but nothing on screen changed near that spot - the click may have missed. "
                            "Use zoom on that area to find the exact position, then try again."), None
            elif name == "hold_keys":
                import gamekeys

                gamekeys.hold(inp.get("keys") or [], inp.get("seconds", 0.6), int(inp.get("look_x") or 0),
                              int(inp.get("look_y") or 0), str(inp.get("click") or ""), stop=self.stop_event.is_set)
            elif name == "drag":
                sx, sy = shot.to_screen(inp["x"], inp["y"])
                ex, ey = shot.to_screen(inp["x2"], inp["y2"])
                if not hands_off:
                    self.ui.point(sx, sy, "")
                    self._sleep(0.4)
                actions.drag(sx, sy, ex, ey)
                self._sleep(0.5)
            elif name == "type_text":
                actions.type_text(inp.get("text", ""))
            elif name == "press_keys":
                actions.press_keys(inp.get("keys", []))
            elif name == "scroll":
                sx, sy = shot.to_screen(inp["x"], inp["y"])
                actions.scroll(sx, sy, inp.get("amount", -3))
            elif name == "open":
                note = actions.open_target(inp.get("target", ""))
                time.sleep(2.0)
                return note, None
            else:
                return f"Unknown tool {name}.", None
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ == "FailSafeException":
                raise Stopped()
            return f"That failed: {e}", None
        rec = quick_undo.recipe(name, inp, before_hwnd)
        if rec:
            quick_undo.UNDO.note(*rec)
        return "Done.", None


def friendly_error(e):
    msg = re.sub(r"(?<![A-Za-z])(cfut_|gsk_|sk-ant-|sk-or-|sk-|AIza|AQ\.)[A-Za-z0-9_\-\.]{8,}", r"\1…", str(e))
    if "Could not route" in msg and "/accounts/" in msg:
        return "Your Cloudflare Account ID is wrong. Put the 32-character Account ID (not the token) in Settings."
    if "Workers Free plan" in msg or "Upgrade to access" in msg:
        return "That Cloudflare model needs a paid plan. Pick 'Qwen 3.8' in Settings - it's free."
    name = type(e).__name__
    if msg == "NO_KEY":
        return "I need an AI key first (Claude, OpenRouter or Cloudflare). Open Settings or the tutorial and add it."
    if msg == "NO_MODEL":
        return "Pick an AI model in Settings first."
    if "OLLAMA_DOWN" in msg:
        return ("The offline brain isn't running. Open Ollama (install it from ollama.com if you haven't), "
                "then try again.")
    if "OLLAMA_EMPTY" in msg:
        return "Ollama has no models yet. Open a terminal and run:  ollama pull qwen3-vl:8b  (then try again)."
    if "OLLAMA_NO_TOOLS" in msg:
        return ("None of your Ollama models can use Tin's tools. Run:  ollama pull qwen3-vl:8b  in a terminal, "
                "then pick it in Settings.")
    if "authentication" in name.lower() or msg.startswith("401") or "401" in msg[:40]:
        return "Your API key was rejected. Check it in Settings."
    if msg.startswith("402") or "credit" in msg.lower() or "billing" in msg.lower():
        return "Your account is out of credit. Top it up on your AI provider's website."
    if "image" in msg.lower() and ("support" in msg.lower() or "vision" in msg.lower()):
        return "That model can't see images. Pick a different model in Settings."
    if "not_found" in msg or "404" in msg:
        return "That AI model wasn't found. Pick another model in Settings."
    if msg.startswith(("503", "529")) or "high demand" in msg.lower() or "overloaded" in msg.lower():
        return "The AI's servers are very busy right now. Wait a minute and try again, or switch provider in Settings."
    if "rate" in name.lower() or msg.startswith("429") or "quota" in msg.lower() or "exhausted" in msg.lower():
        return ("You've hit the provider's limit for now (free plans allow only so many requests). "
                "Wait a minute - or until tomorrow - or switch to another provider in Settings.")
    if msg.startswith("504") or "timeout" in name.lower():
        return "The AI took too long to answer - its servers seem busy. Try again, or switch model/provider in Settings."
    offline = ("connect" in name.lower() or "connection" in msg.lower() or "getaddrinfo" in msg.lower()
               or "name resolution" in msg.lower() or "network is unreachable" in msg.lower()
               or "failed to establish" in msg.lower() or "max retries" in msg.lower())
    if offline:
        return ("I'm offline right now, so I can't use the AI brain - but I can still do local things: "
                "open apps, tell the time, set timers, take a screenshot, play music. Try one of those.")
    return f"Something went wrong: {msg[:200]}"
