"""Run the LangSmith eval dataset against the live agent and record an experiment.

The dataset in LangSmith is the source of truth: add examples to it from traces in the
LangSmith UI. evals/dataset.json only seeds it the first time (--seed).

Makes live Gemini and yfinance calls, so it is not part of pytest. Needs GEMINI_API_KEY and
LANGSMITH_API_KEY (in .env). Free-tier Gemini quota is small: check --dry-run first.

  python scripts/run_evals.py --seed              # create the dataset from evals/dataset.json
  python scripts/run_evals.py --dry-run           # list examples and estimated Gemini calls
  python scripts/run_evals.py                     # full graph (parse, dispatch, workers, synthesize)
  python scripts/run_evals.py --mode routing      # parse_query + dispatch only, no synthesize call
  python scripts/run_evals.py --only buy-broad,not-found
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from langsmith import Client, evaluate  # noqa: E402

from evals.evaluators import score_run  # noqa: E402
from src.graph import graph, route_after_parse  # noqa: E402
from src.llm import MODEL  # noqa: E402
from src.nodes.dispatch import dispatch  # noqa: E402
from src.nodes.parse_query import parse_query  # noqa: E402
from src.state import AgentState  # noqa: E402
from src.tracing import run_config  # noqa: E402

SEED_PATH = ROOT / "evals" / "dataset.json"
DEFAULT_DATASET = "bull-bear-agent"

# Gemini calls per example: parse_query extract (+ clarifying question), dispatch, synthesize.
# Examples without an expected status are counted as a full resolved run.
CALLS = {
    "full": {"resolved": 3, "clarify": 2, "ambiguous": 1, "not_found": 1},
    "routing": {"resolved": 2, "clarify": 2, "ambiguous": 1, "not_found": 1},
}


def run_full(inputs: dict) -> dict:
    result = graph.invoke({"user_query": inputs["user_query"]}, config=run_config("eval"))
    return AgentState.model_validate(result).model_dump(mode="json") | {"mode": "full"}


def run_routing(inputs: dict) -> dict:
    """parse_query, then dispatch if a ticker resolved; skips workers and synthesize."""
    state = AgentState(user_query=inputs["user_query"])
    state = state.model_copy(update=parse_query(state))
    if route_after_parse(state) == "dispatch":
        state = state.model_copy(update=dispatch(state))
    return state.model_dump(mode="json") | {"mode": "routing"}


def seed_dataset(client: Client, name: str) -> None:
    """Create the LangSmith dataset from evals/dataset.json. Refuses if it already exists."""
    if client.has_dataset(dataset_name=name):
        sys.exit(f"Dataset {name!r} already exists; add examples in the LangSmith UI instead")
    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    dataset = client.create_dataset(name, description="Seeded from evals/dataset.json; curated in LangSmith")
    client.create_examples(
        dataset_id=dataset.id,
        examples=[{"inputs": e["inputs"], "outputs": e["outputs"], "metadata": {"id": e["id"]}} for e in seed],
    )
    print(f"Created dataset {name!r} with {len(seed)} examples")


def example_id(example) -> str:
    return (example.metadata or {}).get("id") or str(example.id)[:8]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", default=DEFAULT_DATASET, help=f"LangSmith dataset name (default {DEFAULT_DATASET})")
    parser.add_argument("--mode", choices=["full", "routing"], default="full")
    parser.add_argument("--only", help="comma-separated example ids (metadata id, or first 8 chars of the uuid)")
    parser.add_argument("--seed", action="store_true", help="create the dataset from evals/dataset.json and exit")
    parser.add_argument("--dry-run", action="store_true", help="list examples and estimated calls; no Gemini calls")
    args = parser.parse_args()

    client = Client()
    if args.seed:
        seed_dataset(client, args.dataset)
        return
    if not client.has_dataset(dataset_name=args.dataset):
        sys.exit(f"Dataset {args.dataset!r} not found; create it with --seed")

    examples = list(client.list_examples(dataset_name=args.dataset))
    if args.only:
        wanted = set(args.only.split(","))
        unknown = wanted - {example_id(e) for e in examples}
        if unknown:
            sys.exit(f"Unknown example ids: {sorted(unknown)}")
        examples = [e for e in examples if example_id(e) in wanted]

    calls = sum(CALLS[args.mode].get((e.outputs or {}).get("status"), 3) for e in examples)
    print(f"{len(examples)} examples, mode={args.mode}, model={MODEL}, ~{calls} Gemini calls (excluding retries)")
    if args.dry_run:
        for e in examples:
            status = (e.outputs or {}).get("status", "?")
            print(f"  {example_id(e):<18} {status:<10} {e.inputs.get('user_query')}")
        return

    data = examples if args.only else args.dataset
    evaluate(
        run_full if args.mode == "full" else run_routing,
        data=data,
        evaluators=[score_run],
        experiment_prefix=f"{args.mode}-{MODEL}",
        metadata={"mode": args.mode, "model": MODEL},
        max_concurrency=1,  # free-tier rate limits; runs one example at a time
        client=client,
    )


if __name__ == "__main__":
    main()
