from src import tracing


def test_run_config_names_and_tags_the_trace():
    config = tracing.run_config("api")
    assert config["run_name"] == "research"
    assert "api" in config["tags"] and config["metadata"]["source"] == "api"


def test_flush_is_a_no_op_when_tracing_is_off(monkeypatch):
    monkeypatch.setattr(tracing, "tracing_is_enabled", lambda: False)
    monkeypatch.setattr(tracing, "wait_for_all_tracers", lambda: (_ for _ in ()).throw(AssertionError("called")))
    tracing.flush_traces()
