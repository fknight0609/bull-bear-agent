"""API tests: Gemini and the fetch tools are stubbed, so the real graph runs with no network calls."""

import importlib

import pytest
from fastapi.testclient import TestClient

import api.index as api_module
from api.index import app
from src.graph import graph
from src.nodes import dispatch as dispatch_module
from src.nodes import financials as financials_module
from src.nodes import parse_query as parse_module
from src.nodes import price_history as price_history_module
from src.nodes import sector_performance as sector_performance_module
from src.nodes import synthesize as synthesize_module
from src.state import Answer, Thesis, ThesisPoint
from tests.test_workers import FUNDAMENTALS, PRICE_HISTORY, SECTOR_PERFORMANCE

client = TestClient(app)

THESIS = Thesis(
    summary="Nvidia's margins are strong.",
    bull_points=[ThesisPoint(claim="Gross margin is high.", evidence=["financials.gross_margin"])],
    bear_points=[],
    missing=["price_history: not dispatched", "sector_performance: not dispatched"],
    overall=["One.", "Two.", "Three."],
)
ANSWER = Answer(text="Nvidia's gross margin is 70.0%.", evidence=["financials.gross_margin"])
ALL = ["price_history", "sector_performance", "financials"]


@pytest.fixture
def stubbed(monkeypatch):
    """Stub every external call. Returns a dict the test can tweak before posting."""
    cfg = {"companies": ["Nvidia"], "workers": ALL, "question": "Which company?"}
    seen: dict = {}

    def fake_answer(user_query, question, answer):
        seen["answer"] = (user_query, question, answer)
        return cfg["companies"]

    monkeypatch.setattr(parse_module, "extract_companies", lambda user_query: cfg["companies"])
    monkeypatch.setattr(parse_module, "extract_companies_from_answer", fake_answer)
    monkeypatch.setattr(parse_module, "ask_clarifying_question", lambda q, reason, options: cfg["question"])
    monkeypatch.setattr(dispatch_module, "choose_workers", lambda q, name, ticker: cfg["workers"])
    monkeypatch.setattr(synthesize_module, "write_thesis", lambda *args: THESIS)
    monkeypatch.setattr(synthesize_module, "write_answer", lambda *args: ANSWER)
    monkeypatch.setattr(price_history_module, "fetch_price_history", lambda t: PRICE_HISTORY)
    monkeypatch.setattr(sector_performance_module, "fetch_sector_performance", lambda t: SECTOR_PERFORMANCE)
    monkeypatch.setattr(financials_module, "fetch_financials", lambda t: FUNDAMENTALS)
    cfg["seen"] = seen
    return cfg


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_several_workers_return_report_with_verdict(stubbed) -> None:
    response = client.post("/api/research", json={"query": "  Should I buy Nvidia?  "})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    report = body["report"]
    assert report["ticker"] == "NVDA"
    assert report["bull_points"] == ["Gross margin is high."]
    assert report["overall"] == ["One.", "Two.", "Three."]
    assert report["verdict"]["overall"] == "leans_bullish"
    assert report["verdict"]["confidence"] == "high"
    assert "missing" not in report and "findings" not in body


def test_one_worker_returns_answer_with_facts_and_trace(stubbed) -> None:
    stubbed["workers"] = ["financials"]
    body = client.post("/api/research", json={"query": "What is Nvidia's gross margin?"}).json()
    assert body["status"] == "answer"
    assert body["report"] is None
    assert body["answer"]["text"] == "Nvidia's gross margin is 70.0%."
    assert body["answer"]["facts"] == [{"label": "Gross margin", "value": "70.0%"}]
    assert body["trace"]["nodes"] == {
        "parse_query": "ran",
        "dispatch": "ran",
        "financials": "ran",
        "synthesize": "ran",
        "price_history": "skipped",
        "sector_performance": "skipped",
    }
    assert [s["node"] for s in body["trace"]["steps"]] == ["parse_query", "dispatch", "financials", "synthesize"]


def test_clarifying_question_then_answer_resumes(stubbed) -> None:
    stubbed["companies"] = []
    first = client.post("/api/research", json={"query": "How is Apple's competitor doing?"}).json()
    assert first["status"] == "needs_answer"
    assert first["question"] == "Which company?"
    assert first["trace"]["ended"] == "ask_user"

    stubbed["companies"] = ["Nvidia"]
    second = client.post("/api/research", json={"query": "Nvidia", "previous": first["previous"]}).json()
    assert second["status"] == "done"
    assert stubbed["seen"]["answer"] == ("How is Apple's competitor doing?", "Which company?", "Nvidia")


def test_ambiguous_then_pick_resumes(stubbed) -> None:
    stubbed["companies"] = ["Apple"]
    first = client.post("/api/research", json={"query": "Is Apple a buy?"}).json()
    assert first["status"] == "pick"
    assert "Apple Inc." in first["candidates"]

    second = client.post("/api/research", json={"query": "Is Apple a buy?", "chosen_company": "Apple Inc."}).json()
    assert second["status"] == "done"
    assert second["report"]["ticker"] == "AAPL"


def test_not_found(stubbed) -> None:
    stubbed["companies"] = ["Zentrova Labs"]
    body = client.post("/api/research", json={"query": "Zentrova Labs"}).json()
    assert body["status"] == "not_found"
    assert body["report"] is None


def test_failed_worker_marks_report_partial_and_error_stays_in_trace(stubbed, monkeypatch) -> None:
    stubbed["workers"] = ["price_history", "financials"]

    def boom(ticker):
        raise RuntimeError("yfinance timeout")

    monkeypatch.setattr(financials_module, "fetch_financials", boom)
    body = client.post("/api/research", json={"query": "Should I buy Nvidia?"}).json()
    assert body["report"]["partial"] is True
    assert "yfinance timeout" not in str(body["report"])
    assert body["trace"]["nodes"]["financials"] == "failed"
    step = next(s for s in body["trace"]["steps"] if s["node"] == "financials")
    assert "yfinance timeout" in step["error"]


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_empty_query_rejected(query: str) -> None:
    assert client.post("/api/research", json={"query": query}).status_code == 422


def test_overlong_query_rejected() -> None:
    assert client.post("/api/research", json={"query": "x" * 501}).status_code == 422


def test_old_research_route_is_gone() -> None:
    assert client.post("/research", json={"query": "Nvidia"}).status_code == 404


def test_graph_exception_hides_details(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("secret-api-key-leak")

    monkeypatch.setattr(graph, "stream", boom)
    response = client.post("/api/research", json={"query": "Nvidia"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Research failed"}
    assert "secret-api-key-leak" not in response.text


def test_expose_errors_is_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("visible-when-enabled")

    monkeypatch.setattr(graph, "stream", boom)
    monkeypatch.setenv("EXPOSE_ERRORS", "1")
    response = client.post("/api/research", json={"query": "Nvidia"})
    assert response.status_code == 500
    assert response.json()["error"] == "RuntimeError: visible-when-enabled"


@pytest.mark.parametrize("env, expected", [("production", 404), ("preview", 200), (None, 200)])
def test_docs_only_outside_production(monkeypatch, env, expected) -> None:
    if env is None:
        monkeypatch.delenv("VERCEL_ENV", raising=False)
    else:
        monkeypatch.setenv("VERCEL_ENV", env)
    module = importlib.reload(api_module)
    try:
        test_client = TestClient(module.app)
        assert test_client.get("/api/docs").status_code == expected
        assert test_client.get("/api/openapi.json").status_code == expected
    finally:
        monkeypatch.delenv("VERCEL_ENV", raising=False)
        importlib.reload(api_module)
