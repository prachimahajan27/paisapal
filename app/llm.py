"""Provider layer so the assistant works with Gemini (default) or Anthropic.

Neutral conversation format used by the assistant:
  {"role": "user", "text": "..."}
  {"role": "assistant", "text": "...", "tool_calls": [{"id","name","args"}], "raw": <provider object or None>}
  {"role": "tool", "results": [{"id","name","output": dict}]}

CLI:  python -m app.llm --list-models      python -m app.llm --ping
"""
import json
import os
import sys
import time
from dataclasses import dataclass, field


class LLMError(Exception):
    pass


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list = field(default_factory=list)
    raw: object = None


def load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


# ---------------------------------------------------------------- Gemini
def gemini_tools(tools, types):
    decls = []
    for t in tools:
        schema = t["input_schema"]
        kw = {"name": t["name"], "description": t["description"]}
        if schema.get("properties"):          # Gemini rejects empty object schemas
            kw["parameters"] = schema
        decls.append(types.FunctionDeclaration(**kw))
    return [types.Tool(function_declarations=decls)]


def gemini_contents(msgs, types):
    out = []
    for m in msgs:
        if m["role"] == "user":
            out.append(types.Content(role="user", parts=[types.Part(text=m["text"])]))
        elif m["role"] == "assistant":
            if m.get("raw") is not None:      # keep Gemini's own content (thought signatures etc.)
                out.append(m["raw"])
                continue
            parts = []
            if m.get("text"):
                parts.append(types.Part(text=m["text"]))
            for c in m.get("tool_calls") or []:
                parts.append(types.Part(function_call=types.FunctionCall(name=c["name"], args=c["args"])))
            out.append(types.Content(role="model", parts=parts or [types.Part(text=" ")]))
        elif m["role"] == "tool":
            out.append(types.Content(role="user", parts=[
                types.Part.from_function_response(name=r["name"], response={"result": r["output"]})
                for r in m["results"]]))
    return out


def parse_gemini(resp):
    cands = getattr(resp, "candidates", None) or []
    content = cands[0].content if cands else None
    if content is None or not getattr(content, "parts", None):
        return LLMResponse()
    text, calls = "", []
    for i, p in enumerate(content.parts):
        fc = getattr(p, "function_call", None)
        if fc:
            calls.append({"id": f"call_{i}", "name": fc.name, "args": dict(fc.args or {})})
        elif getattr(p, "text", None) and not getattr(p, "thought", False):
            text += p.text
    return LLMResponse(text=text, tool_calls=calls, raw=content)


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key=None, model=None):
        from google import genai
        from google.genai import types
        key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not key:
            raise LLMError("Set GEMINI_API_KEY (get one free at https://aistudio.google.com/apikey).")
        self.types = types
        self.client = genai.Client(api_key=key)
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    def generate(self, system, msgs, tools):
        t = self.types
        cfg = t.GenerateContentConfig(system_instruction=system, tools=gemini_tools(tools, t))
        contents = gemini_contents(msgs, t)
        for attempt in range(3):
            try:
                resp = self.client.models.generate_content(model=self.model, contents=contents, config=cfg)
                return parse_gemini(resp)
            except Exception as e:
                s = str(e)
                if ("503" in s or "UNAVAILABLE" in s) and attempt < 2:
                    time.sleep(2 * (attempt + 1))
                    continue
                if "429" in s or "RESOURCE_EXHAUSTED" in s:
                    raise LLMError("Gemini free-tier limit hit (per-minute or per-day). Wait a bit, or set "
                                   "GEMINI_MODEL to another model (python -m app.llm --list-models).") from e
                if "404" in s or "NOT_FOUND" in s:
                    raise LLMError(f"Model '{self.model}' not available. Run: python -m app.llm --list-models") from e
                raise LLMError(f"Gemini error: {s[:300]}") from e


# ---------------------------------------------------------------- Anthropic
def anthropic_messages(msgs):
    out = []
    for m in msgs:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["text"]})
        elif m["role"] == "assistant":
            blocks = []
            if m.get("text"):
                blocks.append({"type": "text", "text": m["text"]})
            for c in m.get("tool_calls") or []:
                blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]})
            out.append({"role": "assistant", "content": blocks or [{"type": "text", "text": " "}]})
        elif m["role"] == "tool":
            out.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": r["id"], "content": json.dumps(r["output"], default=str)}
                for r in m["results"]]})
    return out


def parse_anthropic(resp):
    text, calls = "", []
    for b in resp.content:
        if b.type == "text":
            text += b.text
        elif b.type == "tool_use":
            calls.append({"id": b.id, "name": b.name, "args": dict(b.input or {})})
    return LLMResponse(text=text, tool_calls=calls)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key=None, model=None):
        import anthropic
        if not (api_key or os.getenv("ANTHROPIC_API_KEY")):
            raise LLMError("Set ANTHROPIC_API_KEY.")
        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.model = model or os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

    def generate(self, system, msgs, tools):
        try:
            resp = self.client.messages.create(model=self.model, max_tokens=1500, system=system,
                                               tools=tools, messages=anthropic_messages(msgs))
        except Exception as e:
            raise LLMError(f"Anthropic error: {str(e)[:300]}") from e
        return parse_anthropic(resp)


# ---------------------------------------------------------------- factory
def provider_name():
    load_env()
    return os.getenv("LLM_PROVIDER", "gemini").lower()


def configured():
    """(ok, message) - is an API key present for the chosen provider?"""
    name = provider_name()
    if name == "anthropic":
        return bool(os.getenv("ANTHROPIC_API_KEY")), "Set ANTHROPIC_API_KEY in .env"
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")), \
        "Set GEMINI_API_KEY in .env (free key: https://aistudio.google.com/apikey)"


def make_provider():
    name = provider_name()
    if name == "anthropic":
        return AnthropicProvider()
    if name == "gemini":
        return GeminiProvider()
    raise LLMError(f"Unknown LLM_PROVIDER '{name}' (use gemini or anthropic)")


if __name__ == "__main__":
    load_env()
    if "--list-models" in sys.argv:
        p = GeminiProvider()
        for m in p.client.models.list():
            if "generateContent" in (getattr(m, "supported_actions", None) or []):
                print(m.name.replace("models/", ""))
    elif "--ping" in sys.argv:
        p = make_provider()
        r = p.generate("Reply with the single word OK.", [{"role": "user", "text": "ping"}], [])
        print(f"{p.name}/{p.model}:", r.text.strip() or "(empty reply)")
    else:
        print(__doc__)
