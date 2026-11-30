import json
from pathlib import Path

from evals.evaluators import run_status, score_run
from src.state import AgentState, Finding, Thesis, ThesisPoint
from src.tools.resolve_ticker import TickerResolution
from tests.test_workers import FUNDAMENTALS, PRICE_HISTORY

RESOLVED = TickerResolution(is_present="yes", ticker="NVDA")


def outputs(mode: str = "full", **fields) -> dict:
    """Final state as the eval target returns it: JSON plus mode."""
    return AgentState(user_query="q", **fields).model_dump(mode="json") | {"mode": mode}


def scores(result: dict) -> dict[str, float]:
    return {r["key"]: r["score"] for r in result["results"]}


def thesis(*claims: tuple[str, list[str]], summary: str = "s", missing: list[str] | None = None) -> Thesis:
    return Thesis(
        summary=summary,
        bull_points=[ThesisPoint(claim=c, evidence=e) for c, e in claims],
        bear_points=[],
        missing=missing if missing is not None else [],
    )


FINANCIALS_ONLY = dict(
    resolution=RESOLVED,
    mandates_dispatched=["financials"],
    findings=[Finding(source="financials", data=FUNDAMENTALS)],
)
EXPECT_FINANCIALS = {"status": "resolved", "ticker": "NVDA", "required_workers": ["financials"], "allowed_workers": ["financials"]}
MISSING_TWO = ["price_history: not dispatched", "sector_performance: not dispatched"]


def test_dataset_examples_are_well_formed():
    examples = json.loads((Path(__file__).parent.parent / "evals" / "dataset.json").read_text())
    assert len({e["id"] for e in examples}) == len(examples)
    for e in examples:
        assert e["outputs"]["status"] in {"resolved", "ambiguous", "not_found", "clarify"}
        assert e["inputs"]["user_query"]


def test_run_status():
    assert run_status(AgentState(user_query="q", clarifying_question="Which?")) == "clarify"
    assert run_status(AgentState(user_query="q", resolution=RESOLVED)) == "resolved"
    assert run_status(AgentState(user_query="q", resolution=TickerResolution(is_present="ambiguous"))) == "ambiguous"
    assert run_status(AgentState(user_query="q", resolution=TickerResolution(is_present="no"))) == "not_found"


def test_grounded_full_run_scores_all_ones():
    t = thesis(("Gross margin is 70.0%", ["financials.gross_margin"]), missing=MISSING_TWO)
    result = scores(score_run(outputs(**FINANCIALS_ONLY, thesis=t), EXPECT_FINANCIALS))
    assert result == {
        "status": 1, "ticker": 1, "dispatch": 1, "thesis_present": 1,
        "evidence_valid": 1, "evidence_coverage": 1, "percent_grounded": 1, "missing_complete": 1,
    }


def test_dispatch_outside_allowed_set_fails():
    state = FINANCIALS_ONLY | {"mandates_dispatched": ["financials", "price_history"]}
    assert scores(score_run(outputs("routing", **state), EXPECT_FINANCIALS))["dispatch"] == 0


def test_dispatch_missing_required_worker_fails():
    expected = {"status": "resolved", "required_workers": ["price_history", "financials"]}
    assert scores(score_run(outputs("routing", **FINANCIALS_ONLY), expected))["dispatch"] == 0


def test_routing_mode_skips_thesis_metrics():
    result = scores(score_run(outputs("routing", **FINANCIALS_ONLY), EXPECT_FINANCIALS))
    assert set(result) == {"status", "ticker", "dispatch"}


def test_ungrounded_percent_and_unknown_evidence_are_flagged():
    t = thesis(
        ("Gross margin is 70%", ["financials.gross_margin"]),
        ("Net margin is 55%", ["financials.made_up"]),
        missing=MISSING_TWO,
    )
    result = scores(score_run(outputs(**FINANCIALS_ONLY, thesis=t), EXPECT_FINANCIALS))
    assert result["percent_grounded"] == 0.5  # 70% matches 70.0%; 55% matches nothing (net is 40.0%)
    assert result["evidence_valid"] == 0


def test_point_without_evidence_lowers_coverage():
    t = thesis(("Margins are strong", ["financials.gross_margin"]), ("Demand looks good", []), missing=MISSING_TWO)
    assert scores(score_run(outputs(**FINANCIALS_ONLY, thesis=t), EXPECT_FINANCIALS))["evidence_coverage"] == 0.5


def test_errored_worker_must_be_listed_in_missing():
    state = dict(
        resolution=RESOLVED,
        mandates_dispatched=["price_history", "financials"],
        findings=[Finding(source="financials", data=FUNDAMENTALS), Finding(source="price_history", error="timeout")],
    )
    t = thesis(missing=["sector_performance: not dispatched"])
    result = scores(score_run(outputs(**state, thesis=t), {"status": "resolved"}))
    assert result["missing_complete"] == 0


def test_findings_round_trip_through_json():
    state = FINANCIALS_ONLY | {"findings": [Finding(source="price_history", data=PRICE_HISTORY)], "mandates_dispatched": ["price_history"]}
    t = thesis(("Up 10.0% in 30 days", ["price_history.pct_change_30d"]), missing=["sector_performance", "financials"])
    result = scores(score_run(outputs(**state, thesis=t), {"status": "resolved"}))
    assert result["evidence_valid"] == 1 and result["percent_grounded"] == 1


def test_missing_thesis_on_resolved_full_run_fails():
    assert scores(score_run(outputs(**FINANCIALS_ONLY), EXPECT_FINANCIALS))["thesis_present"] == 0


def test_ambiguous_example():
    state = dict(resolution=TickerResolution(is_present="ambiguous", candidates=["Apple Inc.", "Apple Hospitality REIT, Inc."]))
    result = scores(score_run(outputs(**state), {"status": "ambiguous", "candidates_include": ["Apple Inc."]}))
    assert result == {"status": 1, "candidates": 1}


def test_wrong_status_on_clarify_example():
    assert scores(score_run(outputs(**FINANCIALS_ONLY), {"status": "clarify"})) == {"status": 0}


def test_example_without_reference_outputs_scores_thesis_only():
    t = thesis(("Gross margin is 70.0%", ["financials.gross_margin"]), missing=MISSING_TWO)
    result = scores(score_run(outputs(**FINANCIALS_ONLY, thesis=t), {}))
    assert "status" not in result and result["thesis_present"] == 1


def test_answer_mode_scores_the_answer_not_a_thesis():
    from src.state import Answer

    answer = Answer(text="Gross margin is 70.0%, not 99%.", evidence=["financials.gross_margin"])
    result = scores(score_run(outputs(**FINANCIALS_ONLY, response_mode="answer", answer=answer), EXPECT_FINANCIALS))
    assert result["answer_present"] == 1 and result["evidence_valid"] == 1
    assert result["percent_grounded"] == 0.5  # 99% is not in the data
    assert "thesis_present" not in result


def test_verdict_must_be_stated_in_summary():
    from src.scoring import score
    from tests.test_workers import FUNDAMENTALS, PRICE_HISTORY

    verdict = score(PRICE_HISTORY, None, FUNDAMENTALS)  # leans bullish; its rules mention 50%
    good = thesis(("Gross margin is above 50%", ["financials.gross_margin"]), summary="Leans bullish.", missing=MISSING_TWO)
    bad = thesis(summary="Looks bearish to me.", missing=MISSING_TWO)
    ok = scores(score_run(outputs(**FINANCIALS_ONLY, thesis=good, verdict=verdict), EXPECT_FINANCIALS))
    assert ok["verdict_stated"] == 1 and ok["percent_grounded"] == 1
    assert scores(score_run(outputs(**FINANCIALS_ONLY, thesis=bad, verdict=verdict), EXPECT_FINANCIALS))["verdict_stated"] == 0
