import pytest

from src.nodes import parse_query as module
from src.nodes.parse_query import parse_query
from src.state import AgentState


@pytest.fixture
def stub(monkeypatch):
    """Stub Gemini: `companies` is what extraction returns; asked questions are recorded."""
    calls: list[dict] = []

    def _stub(companies: list[str]) -> list[dict]:
        monkeypatch.setattr(module, "extract_companies", lambda user_query: companies)

        def fake_ask(user_query, reason, options):
            calls.append({"reason": reason, "options": options})
            return "QUESTION"

        monkeypatch.setattr(module, "ask_clarifying_question", fake_ask)
        return calls

    return _stub


def test_resolved_company_asks_nothing(stub):
    calls = stub(["Tesla"])
    result = parse_query(AgentState(user_query="What do you think of Tesla stock?"))
    assert result["company_name"] == "Tesla"
    assert result["resolution"].ticker == "TSLA"
    assert result["clarifying_question"] is None
    assert calls == []


def test_ticker_ambiguity_is_passed_through_without_question(stub):
    calls = stub(["Apple"])
    result = parse_query(AgentState(user_query="Is Apple a buy?"))
    assert result["resolution"].is_present == "ambiguous"
    assert result["clarifying_question"] is None
    assert calls == []


def test_ticker_not_found_is_passed_through_without_question(stub):
    calls = stub(["Some Nonexistent Company"])
    result = parse_query(AgentState(user_query="Thoughts on Some Nonexistent Company?"))
    assert result["resolution"].is_present == "no"
    assert result["clarifying_question"] is None
    assert calls == []


def test_no_company_mentioned_asks_which(stub):
    calls = stub([])
    result = parse_query(AgentState(user_query="What's the weather?"))
    assert result["company_name"] is None
    assert result["clarifying_question"] == "QUESTION"
    assert calls[0]["options"] == []


def test_multiple_companies_asks_to_pick_one(stub):
    calls = stub(["Tesla", "Microsoft"])
    result = parse_query(AgentState(user_query="Tesla or Microsoft?"))
    assert result["company_name"] is None
    assert result["clarifying_question"] == "QUESTION"
    assert calls[0]["options"] == ["Tesla", "Microsoft"]


def test_chosen_company_skips_gemini_and_resolves_exactly(monkeypatch):
    def fail(*args):
        raise AssertionError("Gemini called")

    monkeypatch.setattr(module, "extract_companies", fail)
    monkeypatch.setattr(module, "ask_clarifying_question", fail)
    result = parse_query(AgentState(user_query="Is Apple a buy?", chosen_company="Apple Inc."))
    assert result["resolution"].ticker == "AAPL"
    assert result["company_name"] == "Apple Inc."


def test_clarification_answer_is_read_with_the_original_question(monkeypatch):
    seen = {}

    def fake(user_query, question, answer):
        seen.update(user_query=user_query, question=question, answer=answer)
        return ["Tesla"]

    monkeypatch.setattr(module, "extract_companies_from_answer", fake)
    state = AgentState(
        user_query="How is Ford's competitor doing?",
        clarification={"question": "Which competitor?", "answer": "Tesla"},
    )
    result = parse_query(state)
    assert result["resolution"].ticker == "TSLA"
    assert seen == {"user_query": "How is Ford's competitor doing?", "question": "Which competitor?", "answer": "Tesla"}


def test_unhelpful_answer_asks_again_with_context(monkeypatch):
    asked = {}

    def fake_ask(q, reason, options):
        asked["q"] = q
        return "Q2"

    monkeypatch.setattr(module, "extract_companies_from_answer", lambda *args: [])
    monkeypatch.setattr(module, "ask_clarifying_question", fake_ask)
    state = AgentState(user_query="hi", clarification={"question": "Which company?", "answer": "not sure"})
    result = parse_query(state)
    assert result["clarifying_question"] == "Q2"
    assert "not sure" in asked["q"]  # the question text includes the answer


def test_gemini_calls_are_recorded_for_the_trace(monkeypatch):
    from types import SimpleNamespace

    from src.llm import record_llm_calls

    fake_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(text='{"companies": ["Tesla"]}'))
    )
    monkeypatch.setattr(module, "client", lambda: fake_client)
    with record_llm_calls() as calls:
        parse_query(AgentState(user_query="Tesla?"))
    assert len(calls) == 1
    assert calls[0].node == "parse_query" and calls[0].prompt == "parse_query.md"
    assert calls[0].variables == {"user_query": "Tesla?"}
    assert calls[0].response == '{"companies": ["Tesla"]}'
