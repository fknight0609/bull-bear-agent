from src.report import build_reply
from src.state import AgentState, Finding, Thesis, ThesisPoint
from src.tools.resolve_ticker import TickerResolution
from tests.test_workers import FUNDAMENTALS

RESOLVED = TickerResolution(is_present="yes", ticker="NVDA")
OK = Finding(source="financials", data=FUNDAMENTALS)


def state(**kwargs) -> AgentState:
    return AgentState(user_query="Should I buy Nvidia?", company_name="Nvidia", **kwargs)


def thesis(bull=("Strong margins.",), bear=("Pricey.",), overall=("A.", "B.", "C."), missing=()) -> Thesis:
    return Thesis(
        summary=" Summary. ",
        bull_points=[ThesisPoint(claim=c, evidence=[]) for c in bull],
        bear_points=[ThesisPoint(claim=c, evidence=[]) for c in bear],
        overall=list(overall),
        missing=list(missing),
    )


def test_clarifying_question_needs_answer_and_carries_previous():
    reply = build_reply(state(clarifying_question="Which one?", resolution=TickerResolution(is_present="no")))
    assert reply.status == "needs_answer"
    assert reply.question == "Which one?"
    assert reply.previous.user_query == "Should I buy Nvidia?"
    assert reply.previous.clarifying_question == "Which one?"


def test_ambiguous_asks_to_pick():
    reply = build_reply(state(resolution=TickerResolution(is_present="ambiguous", candidates=["A Inc.", "B Inc."])))
    assert reply.status == "pick"
    assert reply.candidates == ["A Inc.", "B Inc."]


def test_unresolved_is_not_found():
    assert build_reply(state(resolution=TickerResolution(is_present="no"))).status == "not_found"


def test_done_report_hides_missing_and_strips_text():
    reply = build_reply(
        state(resolution=RESOLVED, findings=[OK], thesis=thesis(missing=["price_history: not dispatched"]))
    )
    assert reply.status == "done"
    assert reply.report.summary == "Summary."
    assert reply.report.partial is False
    assert "missing" not in reply.report.model_dump()


def test_failed_worker_makes_report_partial():
    failed = Finding(source="price_history", error="timeout")
    reply = build_reply(state(resolution=RESOLVED, findings=[OK, failed], thesis=thesis()))
    assert reply.report.partial is True


def test_empty_points_are_dropped_not_shown_blank():
    reply = build_reply(state(resolution=RESOLVED, findings=[OK], thesis=thesis(bear=("", "  "))))
    assert reply.report.bear_points == []
    assert reply.report.bull_points == ["Strong margins."]


def test_fallback_theses_give_no_report():
    no_data = state(resolution=RESOLVED, findings=[Finding(source="financials", error="down")], thesis=thesis())
    assert build_reply(no_data).status == "no_report"
    empty = state(resolution=RESOLVED, findings=[OK], thesis=thesis(bull=(), bear=(), overall=()))
    assert build_reply(empty).status == "no_report"
