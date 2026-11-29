"""Deterministic evaluators for one agent run.

`score_run(outputs, reference_outputs)` takes the final state as JSON (what the API returns,
plus an optional "mode") and the expected outputs from evals/dataset.json, and returns
LangSmith `{"results": [...]}`. Metrics that don't apply to an example are left out rather than
scored, so they don't skew averages. Every reference key is optional (examples added from the
LangSmith UI may have none); with no `status`, thesis metrics run whenever the run resolved. Pure functions: tested in tests/test_evaluators.py."""

import re
from typing import Any, get_args

from src.nodes.synthesize import build_data, evidence_keys
from src.state import AgentState, WorkerName

ALL_WORKERS: list[WorkerName] = list(get_args(WorkerName))
PERCENT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s?%")
PERCENT_TOLERANCE = 0.5  # percentage points; allows "72%" for a data value of "72.1%"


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

    # Rule 1: every percentage in the text matches a fetched or derived figure.
    known = _data_percents(data)
    text = " ".join([thesis.summary] + [p.claim for p in points] + thesis.overall)
    stated = [float(m) for m in PERCENT_RE.findall(text)]
    if stated:
        ungrounded = [s for s in stated if not any(abs(abs(s) - abs(k)) <= PERCENT_TOLERANCE for k in known)]
        score = 1 - len(ungrounded) / len(stated)
        results.append(_result("percent_grounded", score, f"ungrounded: {ungrounded}" if ungrounded else ""))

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
        results += _thesis_results(state)
    return {"results": results}
