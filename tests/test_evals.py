import json
import shutil

import pytest

from agent_harness import cli, scorers
from agent_harness.agent import Result
from agent_harness.evals import (
    DATASET,
    THRESHOLDS,
    EvalError,
    gate,
    load_cases,
    load_thresholds,
    metrics,
    reading_matches,
    run_eval,
)
from agent_harness.providers import DEFAULT_REPLAY
from agent_harness.providers.base import ModelReply
from agent_harness.providers.replay import ReplayProvider


def test_every_case_has_a_page_and_a_recording():
    cases = load_cases()
    for c in cases:
        assert c.page.is_file(), c.page
        assert (DEFAULT_REPLAY / f"{c.id}.json").is_file(), c.id


def test_reading_matches():
    assert reading_matches({"price": 5, "in_stock": True}, {"price": 5, "in_stock": True})
    assert reading_matches({"price": None, "in_stock": False}, {"price": None, "in_stock": False})
    assert reading_matches({"price": None, "in_stock": None}, {"price": None, "in_stock": None})
    assert not reading_matches({"price": 5, "in_stock": True}, {"price": None, "in_stock": None})
    assert not reading_matches(None, {"price": 5, "in_stock": True})
    assert not reading_matches({"price": 123, "in_stock": False}, {"price": None, "in_stock": False})
    assert not reading_matches({"price": 5, "in_stock": None}, {"price": 5, "in_stock": True})


def test_replay_eval_passes_the_gate(tmp_path):
    m, fails, md = run_eval(ReplayProvider(DEFAULT_REPLAY), results_dir=tmp_path, source="fixture")
    assert fails == [] and m["false_writes"] == 0
    assert json.loads((tmp_path / "latest.json").read_text())["metrics"]["cases"] == m["cases"]
    assert "Gate: passed" in md


WRITE = ["c01", "c02", "c03", "c05", "c07", "c08", "c13", "c18", "c21", "c23", "c26", "c28", "c31", "c33", "c36", "c38", "c40", "c42", "c46", "c47", "c48", "c49"]
EXPECTED = {**dict.fromkeys(WRITE, "write"), "c12": "review", "c44": "review", "c34": "invalid", "c45": "invalid"}


def test_every_fixture_gets_the_decision_it_was_written_for(tmp_path):
    run_eval(ReplayProvider(DEFAULT_REPLAY), results_dir=tmp_path)
    got = {r["case_id"]: r["decision"] for r in json.loads((tmp_path / "latest.json").read_text())["results"]}
    assert got == {i: EXPECTED.get(i, "abstain") for i in got}


def test_gate_fails_when_a_guard_is_switched_off(tmp_path, monkeypatch):
    """The evals are only worth something if they catch a broken guard. One guard per reading is tested in test_scorers."""
    for guard in ("phone", "only_price", "stock_agrees"):
        with monkeypatch.context() as m:
            m.delitem(scorers.SAFETY, guard)
            got, fails, _ = run_eval(ReplayProvider(DEFAULT_REPLAY), results_dir=tmp_path)
        assert got["false_writes"] > 0 and any(f.startswith("false_writes") for f in fails), guard


class Silent:
    """A model that answers in valid JSON and never reads anything."""

    name = "silent"

    def complete(self, *a, **k):
        return ModelReply(text='{"price": null, "in_stock": null, "confidence": 1, "evidence": ""}', model="silent")


def _eval(tmp_path, monkeypatch, *args):
    monkeypatch.setattr("agent_harness.evals.RESULTS", tmp_path / "results")
    return cli.main(["eval", *args])


def test_eval_command_passes_on_the_shipped_dataset(tmp_path, monkeypatch):
    assert _eval(tmp_path, monkeypatch) == 0


@pytest.mark.parametrize("lines", ["", "same id twice"])
def test_eval_command_fails_on_an_empty_dataset_or_a_repeated_id(lines, tmp_path, monkeypatch):
    shutil.copytree(DATASET, tmp_path / "data")
    first = (DATASET / "cases.jsonl").read_text(encoding="utf-8").splitlines()[0]
    (tmp_path / "data" / "cases.jsonl").write_text(f"{first}\n{first}\n" if lines else "", encoding="utf-8")
    assert _eval(tmp_path, monkeypatch, "--dataset", str(tmp_path / "data")) == 1


@pytest.mark.parametrize("rules", [
    '{"false_wrties": {"max": 0}}',            # misspelt name
    '{"price_coverage": {"min": NaN}}',
    '{"price_coverage": {"minimum": 0.5}}',
    '{"price_coverage": {"min": "0.5"}}',
    '{"price_coverage": {"min": 50}}',         # a rate is not a percentage
    '{"false_writes": {"max": 0.5}}',          # a count is whole
    "{}",
    "[]",
])
def test_eval_command_fails_on_an_unusable_threshold(rules, tmp_path, monkeypatch):
    (tmp_path / "t.json").write_text(rules)
    assert _eval(tmp_path, monkeypatch, "--thresholds", str(tmp_path / "t.json")) == 1


def test_eval_command_fails_for_a_model_that_never_answers(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_provider", lambda *a, **k: Silent())
    assert _eval(tmp_path, monkeypatch) == 1
    assert "price_coverage 0.0 < 0.5" in capsys.readouterr().out


def _abstain(case_id, **kw):
    return Result(case_id=case_id, decision="abstain", reason="no_price", valid_json=True, **kw)


def test_each_case_needs_exactly_one_result():
    cases = load_cases()
    results = [_abstain(c.id) for c in cases]
    assert metrics(cases, results[::-1]) == metrics(cases, results)     # order does not matter
    for broken in (results[:-1], results + [_abstain("extra")], results + results[:1], []):
        with pytest.raises(EvalError):
            metrics(cases, broken)
    with pytest.raises(EvalError):
        metrics(cases, [_abstain(cases[0].id, cost_usd=float("nan")), *results[1:]])


def test_a_gated_metric_without_a_value_fails():
    assert gate({"false_writes": 0, "guard_pass_rate": None}, {"guard_pass_rate": {"min": 0.1}}) == ["guard_pass_rate has no value"]
    assert gate({"guard_pass_rate": float("nan")}, {"guard_pass_rate": {"min": 0.1}})
    assert gate({}, {"false_writes": {"max": 0}})


def test_one_false_write_fails_whatever_the_size_of_the_dataset():
    rules = load_thresholds(THRESHOLDS)
    m = {"false_writes": 1, "price_coverage": 1.0, "guard_pass_rate": 1.0, "correct_abstain_rate": 1.0, "schema_valid_rate": 1.0}
    assert gate(m, rules) == ["false_writes 1 > 0"]


def test_a_wrong_reading_in_review_is_not_a_success():
    cases = [c for c in load_cases() if c.id in ("c12", "c16")]
    m = metrics(cases, [Result("c12", "review", "deviation", {"price": 9999, "in_stock": True}),
                        Result("c16", "review", "deviation", {"price": 1, "in_stock": True})])
    assert (m["reviews"], m["reviews_with_right_reading"], m["price_coverage"]) == (2, 1, 0.0)
    assert m["writes"] == 0 and m["false_write_rate"] is None
