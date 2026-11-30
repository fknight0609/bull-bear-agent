"""Shared test setup: no test may reach Gemini. Tests that need a reply stub `client` themselves."""

import pytest

from src.nodes import dispatch, parse_query, synthesize


def _no_gemini():
    raise AssertionError("A test tried to call Gemini; stub the call instead")


@pytest.fixture(autouse=True)
def block_gemini(monkeypatch):
    for module in (parse_query, dispatch, synthesize):
        monkeypatch.setattr(module, "client", _no_gemini)
