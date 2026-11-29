"""Deterministic evaluators for one agent run.

`score_run(outputs, reference_outputs)` takes the final state as JSON (what the API returns,
plus an optional "mode") and the expected outputs from evals/dataset.json, and returns
LangSmith `{"results": [...]}`. Metrics that don't apply to an example are left out rather than
scored, so they don't skew averages. Every reference key is optional (examples added from the
LangSmith UI may have none); with no `status`, thesis metrics run whenever the run resolved. Pure functions: tested in tests/test_evaluators.py."""

import re
from typing import Any, Optional, get_args

from src.nodes.synthesize import build_data, evidence_keys
from src.state import AgentState, WorkerName

ALL_WORKERS: list[WorkerName] = list(get_args(WorkerName))
PERCENT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s?%")
PERCENT_TOLERANCE = 0.5  # percentage points; allows "72%" for a data value of "72.1%"
LEAN_WORDS = {"leans_bullish": "bullish", "leans_bearish": "bearish", "mixed": "mixed"}


def run_status(state: AgentState) -> str:
    """Where the run ended: resolved, ambiguous, not_found or clarify."""
    if state.clarifying_question:
        return "clarify"
    if state.resolution and state.resolution.is_present == "yes":
        return "resolved"
    if state.resolution and state.resolution.is_present == "ambiguous":
        return "ambiguous"
    return "not_found"


def _result(key: str, score: float, comment: str = "") -> dict[str, Any]:
    return {"key": key, "score": score, "comment": comment}


def _data_percents(data: dict) -> list[float]:
    return [
        float(value[:-1])
        for section, values in data.items()
        if section != "missing"
        for value in values.values()
        if isinstance(value, str) and value.endswith("%")
    ]


def _routing_results(state: AgentState, expected: dict) -> list[dict]:
    status = run_status(state)
    results = []
    if "status" in expected:
        results.append(_result("status", float(status == expected["status"]), f"got {status}"))

    if "ticker" in expected:
        results.append(_result("ticker", float(state.ticker == expected["ticker"]), f"got {state.ticker}"))

    if "candidates_include" in expected:
        got = state.resolution.candidates if state.resolution else []
        ok = all(c in got for c in expected["candidates_include"])
        results.append(_result("candidates", float(ok), f"got {got}"))

    if "required_workers" in expected and status == "resolved":
        chosen = set(state.mandates_dispatched)
        required = set(expected["required_workers"])
        allowed = set(expected.get("allowed_workers", ALL_WORKERS))
        ok = required <= chosen <= allowed
        results.append(_result("dispatch", float(ok), f"got {sorted(chosen)}"))

    return results


def _known_percents(state: AgentState) -> list[float]:
    """Every percentage the model was given: fetched/derived figures plus the verdict's values and rules."""
    known = _data_percents(build_data(state.findings, state.mandates_dispatched))
    if state.verdict is not None:
        known += [float(m) for m in PERCENT_RE.findall(state.verdict.model_dump_json())]
    return known


def _grounded(text: str, known: list[float]) -> Optional[dict]:
    stated = [float(m) for m in PERCENT_RE.findall(text)]
    if not stated:
        return None
    ungrounded = [s for s in stated if not any(abs(abs(s) - abs(k)) <= PERCENT_TOLERANCE for k in known)]
    score = 1 - len(ungrounded) / len(stated)
    return _result("percent_grounded", score, f"ungrounded: {ungrounded}" if ungrounded else "")


def _answer_results(state: AgentState) -> list[dict]:
    if state.answer is None:
        return [_result("answer_present", 0.0)]
    results = [_result("answer_present", 1.0)]
    valid = evidence_keys(build_data(state.findings, state.mandates_dispatched))
    bad = sorted(k for k in state.answer.evidence if k not in valid)
    results.append(_result("evidence_valid", float(not bad), f"unknown keys: {bad}" if bad else ""))
    grounded = _grounded(state.answer.text, _known_percents(state))
    if grounded:
        results.append(grounded)
    return results


def _thesis_results(state: AgentState) -> list[dict]:
    if state.thesis is None:
        return [_result("thesis_present", 0.0)]
    thesis = state.thesis
    data = build_data(state.findings, state.mandates_dispatched)
    results = [_result("thesis_present", 1.0)]
    points = thesis.bull_points + thesis.bear_points

    # Rule 1: every cited key exists in the data dict synthesize was given.
    valid = evidence_keys(data)
    bad = sorted({k for p in points for k in p.evidence if k not in valid})
    results.append(_result("evidence_valid", float(not bad), f"unknown keys: {bad}" if bad else ""))

    # A point whose keys were all dropped (or never given) is an unsupported claim.
    if points:
        cited = sum(1 for p in points if p.evidence)
        results.append(_result("evidence_coverage", cited / len(points), f"{cited}/{len(points)} points cite data"))

    # Rule 1: every percentage in the text matches a fetched, derived or verdict figure.
    text = " ".join([thesis.summary] + [p.claim for p in points] + thesis.overall)
    grounded = _grounded(text, _known_percents(state))
    if grounded:
        results.append(grounded)

    # The summary states the computed lean and no opposite one.
    if state.verdict is not None:
        summary = thesis.summary.lower()
        word = LEAN_WORDS[state.verdict.overall]
        opposite = {"bullish": "bearish", "bearish": "bullish"}.get(word)
        ok = word in summary and not (opposite and opposite in summary)
        results.append(_result("verdict_stated", float(ok), "" if ok else f"expected '{word}' in summary"))

    # Every errored or undispatched worker is named in `missing`.
    absent = [f.source for f in state.findings if f.error is not None]
    absent += [w for w in ALL_WORKERS if w not in state.mandates_dispatched]
    unlisted = [w for w in absent if not any(w in m for m in thesis.missing)]
    results.append(_result("missing_complete", float(not unlisted), f"not listed: {unlisted}" if unlisted else ""))

    return results


def score_run(outputs: dict, reference_outputs: dict) -> dict:
    """LangSmith evaluator: all applicable metrics for one run."""
    mode = outputs.get("mode", "full")
    state = AgentState.model_validate({k: v for k, v in outputs.items() if k != "mode"})
    reference_outputs = reference_outputs or {}
    results = _routing_results(state, reference_outputs)
    expects_thesis = reference_outputs.get("status", "resolved") == "resolved"
    if mode == "full" and expects_thesis and run_status(state) == "resolved":
        results += _answer_results(state) if state.response_mode == "answer" else _thesis_results(state)
    return {"results": results}
