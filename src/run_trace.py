"""Run the graph and record a step-by-step trace for the UI's "Check traces" panel.

Each step is one node run: when it started, how long it took, what it returned, and the
Gemini calls it made (prompt file, filled-in values, raw reply). Nothing is stored; the trace
covers only this run."""

import time
from typing import Any, Literal, Optional, get_args

from pydantic import BaseModel
from pydantic_core import to_jsonable_python

from src.llm import LLMCall, record_llm_calls
from src.state import AgentState, WorkerName

ALL_WORKERS: list[WorkerName] = list(get_args(WorkerName))

NodeStatus = Literal["ran", "failed", "skipped"]


class TraceStep(BaseModel):
    node: str
    started_ms: int  # since the run started
    duration_ms: int
    output: dict[str, Any]  # the node's state update, as JSON
    llm_calls: list[LLMCall] = []
    error: Optional[str] = None  # a worker's Finding.error


class RunTrace(BaseModel):
    steps: list[TraceStep]
    nodes: dict[str, NodeStatus]  # every graph node that ran, failed or wasn't chosen by dispatch
    ended: Literal["ask_user", "report"]  # END after parse_query (question/candidates) or after synthesize
    total_ms: int


def _worker_error(output: dict[str, Any]) -> Optional[str]:
    findings = output.get("findings") or []
    return next((f.get("error") for f in findings if f.get("error")), None)


def run_with_trace(graph: Any, graph_input: dict, config: Optional[dict] = None) -> tuple[AgentState, RunTrace]:
    """Stream the graph to the end and return its final state together with the trace."""
    started = time.perf_counter()
    elapsed_ms = lambda: int((time.perf_counter() - started) * 1000)  # noqa: E731
    starts: dict[str, int] = {}
    steps: list[TraceStep] = []
    final: dict = {}

    with record_llm_calls() as calls:
        for mode, payload in graph.stream(graph_input, config=config, stream_mode=["tasks", "values"]):
            if mode == "values":
                final = payload
            elif "input" in payload:  # task started
                starts[payload["id"]] = elapsed_ms()
            else:  # task finished
                begun = starts.get(payload["id"], 0)
                output = to_jsonable_python(payload.get("result") or {})
                steps.append(
                    TraceStep(
                        node=payload["name"],
                        started_ms=begun,
                        duration_ms=elapsed_ms() - begun,
                        output=output if isinstance(output, dict) else {"result": output},
                        error=_worker_error(output) if isinstance(output, dict) else None,
                    )
                )

    for step in steps:
        step.llm_calls = [c for c in calls if c.node == step.node]

    state = AgentState.model_validate(final)
    nodes: dict[str, NodeStatus] = {s.node: "failed" if s.error else "ran" for s in steps}
    if "dispatch" in nodes:
        nodes.update({w: "skipped" for w in ALL_WORKERS if w not in state.mandates_dispatched})
    ended = "report" if "synthesize" in nodes else "ask_user"
    return state, RunTrace(steps=steps, nodes=nodes, ended=ended, total_ms=elapsed_ms())
