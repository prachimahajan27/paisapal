from tests.helpers import make_db
from app import assistant, queries
from app.llm import LLMResponse


def call(name, args, i="c1"):
    return {"id": i, "name": name, "args": args}


class FakeProvider:
    """Scripted LLM: replays given responses and records what it was sent."""
    def __init__(self, scripted):
        self.scripted, self.calls = list(scripted), []

    def generate(self, system, msgs, tools):
        self.calls.append([dict(m) for m in msgs])
        return self.scripted.pop(0)


def test_tool_loop_and_history(tmp_path):
    db = make_db(tmp_path)
    p = FakeProvider([
        LLMResponse(tool_calls=[call("get_spend", {"month": "2026-11", "merchant": "Zomato"})]),
        LLMResponse(text="You spent ₹1,072.09 on Zomato in November."),
        LLMResponse(text="OK"),
    ])
    reply = assistant.chat("how much on zomato in nov?", db_path=db, provider=p)
    assert "1,072.09" in reply
    # the number the model saw came from SQL, not from the model
    tool_msg = p.calls[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["results"][0]["output"]["total"] == 1072.09
    # follow-up keeps context from saved history
    assistant.chat("and last month?", db_path=db, provider=p)
    sent = p.calls[2]
    assert sent[0]["text"] == "how much on zomato in nov?" and sent[-1]["text"] == "and last month?"


def test_correction_via_tool(tmp_path):
    db = make_db(tmp_path)
    p = FakeProvider([
        LLMResponse(tool_calls=[call("tag_payee", {"payee": "PALAKGUPTA", "label": "Office scanner"})]),
        LLMResponse(text="Saved: PALAKGUPTA is your Office scanner."),
    ])
    assistant.chat("that payee is my office scanner", db_path=db, provider=p)
    assert queries.get_spend(category="Office scanner", db_path=db)["total"] == 500.0


def test_bad_tool_args_do_not_crash(tmp_path):
    db = make_db(tmp_path)
    assert "error" in assistant.run_tool("get_spend", {"bogus": 1}, db)
    assert "error" in assistant.run_tool("nope", {}, db)


def test_empty_model_reply_is_handled(tmp_path):
    db = make_db(tmp_path)
    r = assistant.chat("hi", db_path=db, provider=FakeProvider([LLMResponse(text="")]))
    assert "rephrase" in r
