"""Graph node: identify the company in the user's query and look up its ticker.

If the node cannot tell which single company the user means, it asks a clarifying
question instead. Ticker lookup outcomes (yes / no / ambiguous) are passed through as-is.

Resuming (client-held state): with `chosen_company` set, the user already picked a candidate,
so the ticker is looked up directly with no Gemini call. With `clarification` set, Gemini reads
the original message together with the question and the user's answer."""

import logging
import time
from pathlib import Path

from pydantic import BaseModel

from src.llm import MODEL, client, note_llm_call
from src.state import AgentState
from src.tools.resolve_ticker import TickerResolution, resolve_ticker

PROMPTS_DIR = Path(__file__).parent.parent / "prompts"

log = logging.getLogger("advisor.parse_query")


class ParsedQuery(BaseModel):
    companies: list[str] = []


def _extract(prompt_name: str, variables: dict[str, str]) -> list[str]:
    prompt = (PROMPTS_DIR / prompt_name).read_text(encoding="utf-8").format(**variables)
    log.info("Gemini call: extract companies (model=%s, prompt=%s)", MODEL, prompt_name)
    started = time.perf_counter()
    response = client().models.generate_content(
        model=MODEL,
        contents=prompt,
        config={"response_mime_type": "application/json", "response_schema": ParsedQuery},
    )
    seconds = time.perf_counter() - started
    log.info("Gemini response in %.2fs: %s", seconds, response.text)
    note_llm_call("parse_query", prompt_name, variables, response.text, seconds)
    companies = ParsedQuery.model_validate_json(response.text).companies
    return [c.strip() for c in companies if c.strip()]


def extract_companies(user_query: str) -> list[str]:
    """Ask Gemini which companies the user mentions; empty if none."""
    return _extract("parse_query.md", {"user_query": user_query})


def extract_companies_from_answer(user_query: str, question: str, answer: str) -> list[str]:
    """Ask Gemini which company the user means, given their answer to a clarifying question."""
    return _extract("parse_answer.md", {"user_query": user_query, "question": question, "answer": answer})


def ask_clarifying_question(user_query: str, reason: str, options: list[str]) -> str:
    """Ask Gemini to phrase a clarifying question, offering `options` when there are any."""
    variables = {"user_query": user_query, "reason": reason, "options": "\n".join(f"- {o}" for o in options) or "(none)"}
    prompt = (PROMPTS_DIR / "clarify_query.md").read_text(encoding="utf-8").format(**variables)
    log.info("Gemini call: clarifying question (model=%s, reason=%r, options=%s)", MODEL, reason, options)
    started = time.perf_counter()
    response = client().models.generate_content(model=MODEL, contents=prompt)
    seconds = time.perf_counter() - started
    log.info("Gemini response in %.2fs: %s", seconds, response.text.strip())
    note_llm_call("parse_query", "clarify_query.md", variables, response.text, seconds)
    return response.text.strip()


def parse_query(state: AgentState) -> dict:
    """Identify the company in `state.user_query` and resolve it, or set `clarifying_question`."""
    user_query = state.user_query
    log.info("Node parse_query entered: user_query=%r", user_query)

    if state.chosen_company:
        resolution = resolve_ticker(state.chosen_company)
        log.info("User picked %r; ticker lookup: %s", state.chosen_company, resolution.model_dump())
        return {"company_name": state.chosen_company, "resolution": resolution, "clarifying_question": None}

    if state.clarification:
        companies = extract_companies_from_answer(
            user_query, state.clarification.question, state.clarification.answer
        )
    else:
        companies = extract_companies(user_query)
    log.info("Companies extracted: %s", companies)

    if not companies:
        log.info("Decision: no company found, asking which one")
        question = ask_clarifying_question(state.question_text, "No company was identified in the message.", [])
        return {"company_name": None, "resolution": TickerResolution(is_present="no"), "clarifying_question": question}

    if len(companies) > 1:
        log.info("Decision: several companies found, asking user to pick one")
        question = ask_clarifying_question(
            state.question_text,
            "The message mentions several companies; only one can be researched at a time.",
            companies,
        )
        return {"company_name": None, "resolution": TickerResolution(is_present="no"), "clarifying_question": question}

    company_name = companies[0]
    resolution = resolve_ticker(company_name)
    log.info("Ticker lookup for %r: %s", company_name, resolution.model_dump())
    return {"company_name": company_name, "resolution": resolution, "clarifying_question": None}
