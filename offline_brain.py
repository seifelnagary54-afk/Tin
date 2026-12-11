"""Tin's lite offline brain: fast answers from a small model on this PC (Ollama), the heynixi way.

A small local model on a laptop without a graphics card is slow at reading a long prompt, a list of 40
tools and a screenshot. So for anything that doesn't need the screen, this asks it much smaller things:

  1. Which tool? - the answer is forced (JSON schema) to be one name from a short list, or "none".
  2. That tool's details - forced to the tool's own argument schema.
  3. Nothing to do? - a plain answer in two or three sentences.

No screenshot, short instructions, short replies, and the model stays loaded. Requests that need the
screen ("click this", "what's on my screen") return False here and go to the full brain instead.
Whatever is picked still goes through the agent's normal checks (Tin asks before risky actions).
"""
import json

import httpx

OLLAMA_URL = "http://127.0.0.1:11434"
CTX = 4096          # plenty for these small prompts, and much faster than a big context
KEEP = "15m"        # Ollama frees the memory after this long without a question

# Tools the lite brain may use: everything that works without seeing the screen and is a single step.
LITE = ["open", "type_text", "press_keys", "pin_note",
        "set_timer", "cancel_timers", "save_note", "read_notes", "read_clipboard", "copy_to_clipboard", "media",
        "system_info", "list_windows", "switch_window", "save_screenshot", "remember", "forget", "list_routines",
        "find_files", "open_path", "weather", "prayer_times", "outlook_inbox", "outlook_read", "outlook_draft"]
# Their result is information for you; a long one is summed up in a sentence or two.
INFO = {"read_notes", "read_clipboard", "system_info", "list_windows", "list_routines", "find_files", "weather",
        "prayer_times", "outlook_inbox", "outlook_read"}
DROP_ARGS = {"why", "needs_confirmation", "speech"}  # the agent's own bookkeeping fields


class LiteError(Exception):
    pass


def _chat(model, messages, fmt=None, num_predict=200, timeout=240):
    body = {"model": model, "messages": messages, "stream": False, "think": False, "keep_alive": KEEP,
            "options": {"num_ctx": CTX, "num_predict": num_predict, "temperature": 0}}
    if fmt is not None:
        body["format"] = fmt
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
        if r.status_code == 400 and "think" in r.text.lower():
            body.pop("think")  # a model that has no thinking switch
            r = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
    except httpx.ConnectError:
        import providers

        raise providers.OpenRouterError("OLLAMA_DOWN")
    if r.status_code >= 400:
        raise LiteError(f"{r.status_code} {r.text[:200]}")
    return ((r.json().get("message") or {}).get("content") or "").strip()


def _json(text):
    try:
        return json.loads(text)
    except Exception:  # noqa: BLE001
        raise LiteError("not JSON")


def _short(desc):
    return desc.split(". ")[0].split(" (")[0][:110]


def _clean_schema(schema):
    props = {k: v for k, v in (schema.get("properties") or {}).items() if k not in DROP_ARGS}
    out = {"type": "object", "properties": props}
    req = [r for r in (schema.get("required") or []) if r in props]
    if req:
        out["required"] = req
    return out


def _recent(history, n=4):
    """The last few exchanges as plain text turns (keeps the prompt small)."""
    out = []
    for m in history[-n:]:
        c = m.get("content")
        if isinstance(c, str) and c.strip():
            out.append({"role": m["role"], "content": c[:600]})
    return out


def pick_tool(model, text, tools):
    lines = "\n".join(f"- {t['name']}: {_short(t['description'])}" for t in tools)
    names = [t["name"] for t in tools] + ["none"]
    system = ("You choose which tool a desktop assistant should use for the user's request.\n"
              f"Tools:\n{lines}\n- none: just answer in words (questions, chat, explanations, writing text "
              "to read).\nReply with the single best tool name.")
    out = _json(_chat(model, [{"role": "system", "content": system}, {"role": "user", "content": text}],
                      fmt={"type": "object", "properties": {"tool": {"type": "string", "enum": names}},
                           "required": ["tool"]}, num_predict=24))
    name = out.get("tool")
    if name not in names:
        raise LiteError("bad tool")
    return name


def tool_args(model, text, tool):
    schema = _clean_schema(tool["input_schema"])
    if not schema["properties"]:
        return {}
    system = (f"Fill in the details for the tool '{tool['name']}' ({_short(tool['description'])}) from the "
              "user's words. Copy values from their words; leave out anything they did not say.")
    inp = _json(_chat(model, [{"role": "system", "content": system}, {"role": "user", "content": text}],
                      fmt=schema, num_predict=160))
    if not isinstance(inp, dict):
        raise LiteError("bad args")
    missing = [r for r in schema.get("required", []) if inp.get(r) in (None, "", [])]
    if missing:
        raise LiteError(f"missing {missing}")
    return inp


def answer(model, text, history, persona="", facts=""):
    system = ("You are Tin, a helpful assistant on the user's Windows PC, working offline. "
              "Answer in plain words, in two or three short sentences unless asked for more. "
              f"{persona}".strip())
    if facts:
        system += f"\n\nUse this information:\n{facts[:2500]}"
    return _chat(model, [{"role": "system", "content": system}] + _recent(history) +
                 [{"role": "user", "content": text}], num_predict=300)


def run(agent, text):
    """Handle `text` with the lite brain. True = done; False = needs the screen (use the full brain).
    Raises on failure so the caller can fall back."""
    if "The user highlighted this text on screen" not in text and agent.SCREEN_WORDS.search(text):
        return False
    model = agent.settings.model_for("ollama")
    if not model:
        return False
    import agent as agent_mod

    by_name = {t["name"]: t for t in agent_mod.TOOLS}
    tools = [by_name[n] for n in LITE if n in by_name]
    agent.ui.state("thinking")
    name = "none" if "The user highlighted this text on screen" in text else pick_tool(model, text, tools)
    agent._check_stop()
    if name == "none":
        reply = answer(model, text, agent.history)
    else:
        inp = tool_args(model, text, by_name[name])
        agent._check_stop()
        result, _ = agent._do(name, inp, None)
        agent._check_stop()
        result = (result or "").strip()
        if name in INFO and len(result) > 280:
            reply = answer(model, text, agent.history, facts=result)
        elif name in INFO or (result and result not in ("Done.",) and "said NO" not in result):
            reply = result
        elif "said NO" in result:
            reply = "Okay, I won't."
        else:
            reply = "Done."
    reply = reply or "Done."
    agent.ui.say(reply, final=True)
    agent.history = (agent.history + [{"role": "user", "content": text},
                                      {"role": "assistant", "content": reply}])[-12:]
    return True
