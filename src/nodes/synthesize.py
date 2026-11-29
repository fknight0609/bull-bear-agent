"""Graph node: turn the workers' findings into the reply.

Python builds the data dict (formatting and arithmetic) and, in report mode, the verdict
(src/scoring.py); Gemini only interprets them.
- answer mode (one worker): a short direct answer citing evidence keys.
- report mode: verdict + bull/bear thesis. With no successful finding, or if Gemini fails,
  a fixed fallback thesis is returned."""

import json
import logging
import time
from pathlib import Path
from typing import Optional, get_args

from src.llm import MODEL, client, note_llm_call
from src.scoring import Verdict, score
from src.state import AgentState, Answer, Finding, Thesis, WorkerName

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"
ALL_WORKERS: list[WorkerName] = list(get_args(WorkerName))

# Fraction fields shown as percentage strings; every other number is rounded to 2 places.
PERCENT_FIELDS = {
    "pct_change_30d",
    "drawdown_from_high",
    "volatility_30d",
    "gross_margin",
    "operating_margin",
    "net_margin",
    "revenue_growth_yoy",
}

# Summaries of the fixed theses written without Gemini; src/report.py shows these as "no report".
NO_DATA_SUMMARY = "No data was available to answer this question."
FAILED_SUMMARY = "Synthesis failed, so no thesis could be written."
FALLBACK_SUMMARIES = {NO_DATA_SUMMARY, FAILED_SUMMARY}

log = logging.getLogger("advisor.synthesize")


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _format_section(data: dict) -> dict:
    return {
        key: _percent(value) if key in PERCENT_FIELDS else round(value, 2) if isinstance(value, float) else value
        for key, value in data.items()
    }


def build_data(findings: list[Finding], mandates_dispatched: list[WorkerName]) -> dict:
    """Pure-Python data dict for the prompt: one section per successful finding, plus derived and missing.
    Each tool's `source` (links, raw inputs) is left out: it is for the user's references, not for Gemini."""
    raw = {f.source: f.data.model_dump(exclude={"source"}) for f in findings if f.data is not None}
    data: dict = {source: _format_section(values) for source, values in raw.items()}

    if "price_history" in raw and "sector_performance" in raw:
        relative = raw["price_history"]["pct_change_30d"] - raw["sector_performance"]["pct_change_30d"]
        data["derived"] = {"relative_return_30d": _percent(relative)}

    data["missing"] = [f"{f.source}: {f.error}" for f in findings if f.error is not None] + [
        f"{w}: not dispatched" for w in ALL_WORKERS if w not in mandates_dispatched
    ]
    return data


def evidence_keys(data: dict) -> set[str]:
    """Every "section.field" key a thesis point may cite."""
    return {f"{section}.{field}" for section, values in data.items() if section != "missing" for field in values}


def _prompt_data(data: dict) -> str:
    """The data dict for a prompt. `missing` (and with it every worker dispatch didn't choose) is left
    out, so Gemini's text never mentions them; Thesis.missing is filled in by Python."""
    return json.dumps({k: v for k, v in data.items() if k != "missing"}, indent=2)


def build_verdict(findings: list[Finding]) -> Optional[Verdict]:
    """Score whatever data arrived (pure Python)."""
    by_source = {f.source: f.data for f in findings if f.data is not None}
    return score(by_source.get("price_history"), by_source.get("sector_performance"), by_source.get("financials"))


def write_answer(user_query: str, company_name: str, ticker: str, data: dict) -> Answer:
    """Ask Gemini for a short, direct answer to a narrow question from `data`."""
    variables = {"user_query": user_query, "company_name": company_name, "ticker": ticker, "data": _prompt_data(data)}
    prompt = (PROMPTS_DIR / "answer.md").read_text(encoding="utf-8").format(**variables)
    log.info("Gemini call: write answer (model=%s, prompt=answer.md)", MODEL)
    started = time.perf_counter()
    response = client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json", "response_schema": Answer},
    )
    seconds = time.perf_counter() - started
    log.info("Gemini response in %.2fs: %s", seconds, response.text)
    note_llm_call("synthesize", "answer.md", variables, response.text, seconds)
    return Answer.model_validate_json(response.text)


def write_thesis(user_query: str, company_name: str, ticker: str, data: dict, verdict: Optional[Verdict]) -> Thesis:
    """Ask Gemini to interpret `data` and explain `verdict` as a bull/bear thesis."""
    failed = [m for m in data["missing"] if not m.endswith(": not dispatched")]
    variables = {
        "user_query": user_query,
        "company_name": company_name,
        "ticker": ticker,
        "data": _prompt_data(data),
        "failed": "\n".join(f"- {m}" for m in failed) or "(none)",
        "verdict": verdict.model_dump_json(indent=2) if verdict else "(none: not enough data to score)",
    }
    prompt = (PROMPTS_DIR / "synthesize.md").read_text(encoding="utf-8").format(**variables)
    log.info("Gemini call: write thesis (model=%s, prompt=synthesize.md)", MODEL)
    started = time.perf_counter()
    response = client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json", "response_schema": Thesis},
    )
    seconds = time.perf_counter() - started
    log.info("Gemini response in %.2fs: %s", seconds, response.text)
    note_llm_call("synthesize", "synthesize.md", variables, response.text, seconds)
    return Thesis.model_validate_json(response.text)


def drop_invalid_evidence(thesis: Thesis, valid: set[str]) -> Thesis:
    """Remove evidence keys that are not in the data dict, warning for each one."""
    for point in thesis.bull_points + thesis.bear_points:
        for key in point.evidence:
            if key not in valid:
                log.warning("Dropped unknown evidence key %r from claim %r", key, point.claim)
        point.evidence = [key for key in point.evidence if key in valid]
    return thesis


def answer(state: AgentState, data: dict) -> dict:
    """Answer mode: a direct reply, or no answer if there is no data or Gemini fails."""
    if not any(f.data is not None for f in state.findings):
        log.info("Decision: no successful findings, no answer")
        return {"answer": None}
    try:
        reply = write_answer(state.question_text, state.company_name, state.ticker, data)
    except Exception:
        log.exception("Answer generation failed")
        return {"answer": None}
    valid = evidence_keys(data)
    for key in reply.evidence:
        if key not in valid:
            log.warning("Dropped unknown evidence key %r from the answer", key)
    reply.evidence = [key for key in reply.evidence if key in valid]
    log.info("Answer written, citing %s", reply.evidence)
    return {"answer": reply}


def synthesize(state: AgentState) -> dict:
    """Write the reply from the findings: `answer` in answer mode, `verdict` + `thesis` otherwise."""
    log.info("Node synthesize entered: %d findings, mode=%s", len(state.findings), state.response_mode)
    data = build_data(state.findings, state.mandates_dispatched)
    log.info("Data built: %s", data)

    if state.response_mode == "answer":
        return answer(state, data)

    if not any(f.data is not None for f in state.findings):
        log.info("Decision: no successful findings, returning fixed thesis without calling Gemini")
        thesis = Thesis(
            summary=NO_DATA_SUMMARY,
            bull_points=[],
            bear_points=[],
            missing=data["missing"],
        )
        return {"thesis": thesis}

    verdict = build_verdict(state.findings)
    log.info("Verdict: %s", verdict.model_dump() if verdict else None)
    try:
        thesis = write_thesis(state.question_text, state.company_name, state.ticker, data, verdict)
    except Exception:
        log.exception("Thesis generation failed, returning fallback thesis")
        return {
            "thesis": Thesis(
                summary=FAILED_SUMMARY,
                bull_points=[],
                bear_points=[],
                missing=data["missing"],
            ),
            "verdict": verdict,
        }

    thesis = drop_invalid_evidence(thesis, evidence_keys(data))
    thesis.missing = data["missing"]  # deterministic: every failed or undispatched worker
    log.info("Thesis written: %d bull, %d bear points", len(thesis.bull_points), len(thesis.bear_points))
    return {"thesis": thesis, "verdict": verdict}
