from types import SimpleNamespace as NS

import pytest

from app import llm
from app.assistant import TOOLS

MSGS = [
    {"role": "user", "text": "zomato in nov?"},
    {"role": "assistant", "text": "", "raw": None,
     "tool_calls": [{"id": "call_0", "name": "get_spend", "args": {"month": "2026-11", "merchant": "Zomato"}}]},
    {"role": "tool", "results": [{"id": "call_0", "name": "get_spend", "output": {"total": 1072.09}}]},
]


def test_anthropic_conversion():
    out = llm.anthropic_messages(MSGS)
    assert out[1]["content"][0]["type"] == "tool_use" and out[1]["content"][0]["input"]["merchant"] == "Zomato"
    assert out[2]["content"][0]["type"] == "tool_result" and "1072.09" in out[2]["content"][0]["content"]


def test_anthropic_parse():
    resp = NS(content=[NS(type="text", text="hi"), NS(type="tool_use", id="x", name="get_spend", input={"a": 1})])
    r = llm.parse_anthropic(resp)
    assert r.text == "hi" and r.tool_calls == [{"id": "x", "name": "get_spend", "args": {"a": 1}}]


def test_gemini_tool_schemas_validate_with_real_sdk():
    types = pytest.importorskip("google.genai.types")
    tools = llm.gemini_tools(TOOLS, types)
    decls = tools[0].function_declarations
    assert len(decls) == len(TOOLS)
    overview = next(d for d in decls if d.name == "get_data_overview")
    assert overview.parameters is None                      # empty schemas are omitted
    spend = next(d for d in decls if d.name == "get_spend")
    assert "merchant" in spend.parameters.properties


def test_gemini_contents_and_parse():
    types = pytest.importorskip("google.genai.types")
    contents = llm.gemini_contents(MSGS, types)
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts[0].function_call.name == "get_spend"
    assert contents[2].parts[0].function_response.response["result"]["total"] == 1072.09

    fake = NS(candidates=[NS(content=NS(parts=[
        NS(function_call=NS(name="get_spend", args={"month": "2026-11", "limit": 5.0}), text=None, thought=False),
        NS(function_call=None, text="thinking...", thought=True),
        NS(function_call=None, text="Done.", thought=False)]))])
    r = llm.parse_gemini(fake)
    assert r.text == "Done." and r.tool_calls[0]["args"]["month"] == "2026-11" and r.raw is not None
    assert llm.parse_gemini(NS(candidates=[])).text == ""


def test_provider_selection(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(llm, "load_env", lambda: None)
    ok, hint = llm.configured()
    assert not ok and "GEMINI_API_KEY" in hint
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert llm.configured()[0]
