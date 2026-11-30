from src.nodes.synthesize import FAILED_SUMMARY
from src.report import build_reply
from src.state import AgentState, Finding, Thesis, ThesisPoint
from src.tools.resolve_ticker import TickerResolution
from tests.test_workers import FUNDAMENTALS

RESOLVED = TickerResolution(is_present="yes", ticker="NVDA")
OK = Finding(source="financials", data=FUNDAMENTALS)


def state(**kwargs) -> AgentState:
    return AgentState(user_query="Should I buy Nvidia?", company_name="Nvidia", **kwargs)


def thesis(bull=("Strong margins.",), bear=("Pricey.",), missing=(), summary=" Summary. ") -> Thesis:
    return Thesis(
        summary=summary,
        bull_points=[ThesisPoint(claim=c, evidence=[]) for c in bull],
        bear_points=[ThesisPoint(claim=c, evidence=[]) for c in bear],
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
    failed = state(resolution=RESOLVED, findings=[OK], thesis=thesis(bull=(), bear=(), summary=FAILED_SUMMARY))
    assert build_reply(failed).status == "no_report"


def test_summary_without_points_is_still_a_report():
    reply = build_reply(state(resolution=RESOLVED, findings=[OK], thesis=thesis(bull=(), bear=())))
    assert reply.status == "done" and reply.report.summary == "Summary."


def test_answer_mode_gives_answer_card_with_cited_facts():
    from src.state import Answer

    s = state(
        resolution=RESOLVED,
        findings=[OK],
        mandates_dispatched=["financials"],
        response_mode="answer",
        answer=Answer(text=" Gross margin is 70.0%. ", evidence=["financials.gross_margin", "financials.made_up"]),
    )
    reply = build_reply(s)
    assert reply.status == "answer" and reply.report is None
    assert reply.answer.text == "Gross margin is 70.0%."
    assert [(f.label, f.value) for f in reply.answer.facts] == [("Gross margin", "70.0%")]


def test_answer_without_citations_shows_the_whole_section():
    from src.state import Answer

    s = state(resolution=RESOLVED, findings=[OK], mandates_dispatched=["financials"], response_mode="answer",
              answer=Answer(text="Margins are high.", evidence=[]))
    labels = [f.label for f in build_reply(s).answer.facts]
    assert labels[:2] == ["Gross margin", "Operating margin"] and len(labels) == 7


def test_answer_mode_without_answer_is_no_report():
    s = state(resolution=RESOLVED, findings=[OK], mandates_dispatched=["financials"], response_mode="answer")
    assert build_reply(s).status == "no_report"


def test_report_carries_the_verdict():
    from src.scoring import score
    from tests.test_workers import PRICE_HISTORY

    verdict = score(PRICE_HISTORY, None, FUNDAMENTALS)
    s = state(resolution=RESOLVED, findings=[OK], response_mode="report", thesis=thesis(), verdict=verdict)
    assert build_reply(s).report.verdict == verdict


def _sourced(data, title: str, methods: dict, inputs=(), kind="annual", start=None, end=None):
    from datetime import date, datetime, timezone

    from src.tools.sources import Link, RawFigure, SourceInfo

    source = SourceInfo(
        title=title, links=[Link(label="page", url="https://finance.yahoo.com/quote/NVDA/financials/")],
        period_kind=kind, period_start=start or date(2024, 1, 28), period_end=end or date(2025, 1, 26),
        fetched_at=datetime(2026, 11, 29, tzinfo=timezone.utc),
        inputs=[RawFigure(label=label, value=value, kind=k) for label, value, k in inputs], methods=methods,
    )
    return data.model_copy(update={"source": source})


def test_report_references_list_the_used_figures_with_methods_and_raw_inputs():
    from src.tools.fetch_financials import METHODS

    data = _sourced(FUNDAMENTALS, "NVDA annual financial statements", METHODS,
                    inputs=[("Total Revenue", 130_497_000_000.0, "money"), ("Net Income", -2_500_000.0, "money")])
    point = ThesisPoint(claim="High margins.", evidence=["financials.gross_margin"])
    t = Thesis(summary="Leans bullish.", bull_points=[point], bear_points=[], missing=[])
    reply = build_reply(state(resolution=RESOLVED, findings=[Finding(source="financials", data=data)], thesis=t))
    [ref] = reply.report.references
    assert ref.period == "Fiscal year ended Jan 26, 2025, compared with the year ended Jan 28, 2024"
    assert [(f.label, f.value) for f in ref.inputs] == [("Total Revenue", "$130.50B"), ("Net Income", "−$2.50M")]
    assert [(c.label, c.value, c.method) for c in ref.calculations] == [
        ("Gross margin", "70.0%", "Gross Profit ÷ Total Revenue, latest fiscal year")
    ]


def test_relative_return_is_explained_under_the_sector_reference():
    from datetime import date

    from src.scoring import score
    from src.tools import fetch_price_history, fetch_sector_performance
    from tests.test_workers import PRICE_HISTORY, SECTOR_PERFORMANCE

    daily = dict(kind="daily", start=date(2026, 10, 16), end=date(2026, 11, 27))
    price = _sourced(PRICE_HISTORY, "NVDA daily prices", fetch_price_history.METHODS, **daily)
    sector = _sourced(SECTOR_PERFORMANCE, "Technology sector, tracked by XLK", fetch_sector_performance.METHODS, **daily)
    findings = [Finding(source="price_history", data=price), Finding(source="sector_performance", data=sector)]
    s = state(resolution=RESOLVED, findings=findings, mandates_dispatched=["price_history", "sector_performance"],
              thesis=thesis(), verdict=score(price, sector, None))
    price_ref, sector_ref = build_reply(s).report.references
    assert price_ref.period == "Oct 16, 2026 – Nov 27, 2026 (30 trading days)"
    assert "30-day return vs sector" in [c.label for c in sector_ref.calculations]
    assert "Price vs 20-day average" in [c.label for c in price_ref.calculations]


def test_answer_card_references_follow_the_cited_figures():
    from src.state import Answer
    from src.tools.fetch_financials import METHODS

    data = _sourced(FUNDAMENTALS, "NVDA annual financial statements", METHODS)
    s = state(resolution=RESOLVED, findings=[Finding(source="financials", data=data)], mandates_dispatched=["financials"],
              response_mode="answer", answer=Answer(text="70%.", evidence=["financials.gross_margin"]))
    [ref] = build_reply(s).answer.references
    assert [c.label for c in ref.calculations] == ["Gross margin"]


def test_findings_without_a_source_give_no_references():
    reply = build_reply(state(resolution=RESOLVED, findings=[OK], thesis=thesis()))
    assert reply.report.references == []
