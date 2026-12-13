import json

from agent_harness import scorers
from agent_harness.evals import load_cases, reading_matches, run_eval
from agent_harness.providers import DEFAULT_REPLAY
from agent_harness.providers.replay import ReplayProvider


def test_every_case_has_a_page_and_a_recording():
    cases = load_cases()
    assert len(cases) >= 15
    for c in cases:
        assert c.page.is_file(), c.page
        assert (DEFAULT_REPLAY / f"{c.id}.json").is_file(), c.id


def test_reading_matches():
    assert reading_matches({"price": 5, "in_stock": True}, {"price": 5, "in_stock": True})
    assert reading_matches({"price": None, "in_stock": False}, {"price": None, "in_stock": False})
    assert reading_matches({"price": None, "in_stock": None}, {"price": None, "in_stock": None})
    assert not reading_matches({"price": 5, "in_stock": True}, {"price": None, "in_stock": None})
    assert not reading_matches(None, {"price": 5})


def test_replay_eval_passes_the_gate(tmp_path):
    m, fails, md = run_eval(ReplayProvider(DEFAULT_REPLAY), results_dir=tmp_path, source="fixture")
    assert fails == [] and m["false_write_rate"] == 0
    assert json.loads((tmp_path / "latest.json").read_text())["metrics"]["cases"] == m["cases"]
    assert "Gate: passed" in md


def test_gate_fails_when_a_guard_is_switched_off(tmp_path, monkeypatch):
    """The evals are only worth something if they catch a broken guard."""
    monkeypatch.setattr(scorers, "evidence_in_text", lambda evidence, text: True)
    monkeypatch.setattr(scorers, "MAX_DEVIATION", 1e9)
    monkeypatch.setattr(scorers, "within_deviation", lambda price, ref, max_dev=None: True)
    m, fails, _ = run_eval(ReplayProvider(DEFAULT_REPLAY), results_dir=tmp_path)
    assert m["false_write_rate"] > 0
    assert any(f.startswith("false_write_rate") for f in fails)
