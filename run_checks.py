"""Quick checks for Tin's everyday commands - run after every change:  python run_checks.py

They test the parts that decide WHAT Tin does (no AI calls, no clicks), so a change that breaks "stand on Chrome",
game mode, the learning engine or the tool picker shows up straight away. Prints a list and a score.
"""
import os
import re
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("APPDATA", tempfile.mkdtemp(prefix="tin_checks_"))  # (learning files go to a temp folder)

results = []


def check(name, ok, detail=""):
    results.append((bool(ok), name, detail))


def section(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(fn.__name__, False, f"crashed: {e}")


def perch_commands():
    import perch

    for text, want in [("stand on chrome", ("stand", "chrome")), ("Tin, sit on excel", ("stand", "excel")),
                       ("land on top of spotify", ("stand", "spotify")), ("come back", ("back", None)),
                       ("open chrome", None), ("stand up", None)]:
        got = perch.parse(text)
        check(f"perch: '{text}'", got == want, f"got {got}")


def game_controls():
    import gamekeys

    c = gamekeys.Controller()
    for text, reply in [("forward", "Forward."), ("jump", "Jump!"), ("turn left", "Turning."), ("stop", "Stopped."),
                        ("press f", "F."), ("what time is it", None)]:
        got = c.handle(text)
        check(f"game controls: '{text}'", got == reply, f"got {got}")
    c.release()


def game_mode():
    src = open(os.path.join(HERE, "agent.py"), encoding="utf-8").read()
    ns = {"re": re}
    exec(src[src.index("GAME_RX = re.compile"):src.index("GAME_STEPS")], ns)
    for text, want in [("play chess for me", True), ("play this game for me", True), ("finish this sudoku", True),
                       ("play some music", False), ("play this song", False), ("what game is this", False)]:
        check(f"game mode: '{text}'", bool(ns["GAME_RX"].search(text)) == want)


def learning():
    import experience as x

    x.forget_all()
    x.start("filter the sales column in excel", "excel.exe")
    x.step("Press ctrl + shift + l")
    x.finish("ok", "Done.")
    check("learning: a clean task becomes a recipe", "worked with these steps" in x.context(
        "filter the sales column in excel please", "excel.exe"))
    x.correction("no, I meant the whole sheet", "filter the sales column in excel", "excel.exe")
    check("learning: a correction becomes a lesson", "whole sheet" in x.context("filter the sales in excel", "excel.exe"))
    x.start("bold the title in word", "winword.exe")
    x.finish("ok", "I couldn't find it.")
    check("learning: 'I couldn't...' counts as not done", x.LAST.outcome == "unsure")
    for _ in range(5):
        x.model_result("test-model", False, 9)
    check("learning: a failing model is avoided", not x.model_ok("test-model"))
    check("learning: the report works", "tasks so far" in x.report())


def tool_picker():
    # load agent.py with Windows-only modules stubbed out
    class Any(types.ModuleType):
        def __getattr__(self, n):
            if n.startswith("__"):
                raise AttributeError(n)
            return Any(n)

        def __call__(self, *a, **k):
            return Any("x")

        def __iter__(self):
            return iter([])

        def __mro_entries__(self, b):
            return (object,)

    heavy = ("actions", "winutil", "pyautogui", "pynput", "comtypes", "sounddevice", "PIL", "anthropic", "httpx",
             "tkinter", "screenfind", "imagegen", "render3d", "whiteboard", "wb_live", "paint", "pen", "overlay",
             "voice", "island", "solids", "sprite", "numpy", "soundfile", "speech_recognition")
    saved = {n: sys.modules.get(n) for n in heavy}
    for n in heavy:
        sys.modules[n] = Any(n)
    try:
        import importlib

        agent = importlib.import_module("agent")
        import json

        size = lambda L: sum(len(json.dumps(t, separators=(",", ":"))) for t in L) // 4  # noqa: E731
        full = size(agent.TOOLS)
        for text, most in [("open chrome", 2500), ("set a timer for 10 minutes", 2500),
                           ("draw how a car engine works", 6000)]:
            got = size(agent.pick_tools(text, agent.TOOLS))
            check(f"tool picker: '{text}' small enough", got <= most, f"{got} tokens (all tools: {full})")
        check("tool picker: drawing gets the whiteboard",
              any(t["name"] == "whiteboard" for t in agent.pick_tools("draw a cat", agent.TOOLS)))
    finally:
        for n, m in saved.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m


if __name__ == "__main__":
    t0 = time.time()
    for fn in (perch_commands, game_controls, game_mode, learning, tool_picker):
        section(fn)
    good = sum(1 for ok, _, _ in results if ok)
    for ok, name, detail in results:
        print(("  OK  " if ok else "  FAIL") + f"  {name}" + (f"   ({detail})" if detail and not ok else ""))
    print(f"\n{good}/{len(results)} checks passed in {time.time() - t0:.1f}s")
    sys.exit(0 if good == len(results) else 1)
