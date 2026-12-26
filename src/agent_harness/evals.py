"""Offline eval: run the agent over the labelled cases, score it, gate on thresholds.

Two things are measured apart, because they fail apart:

    the model   did its raw reading match the label?           (raw_accuracy; reported, not gated)
    the guards  did a wrong reading ever get stored, and did   (false_writes, guard_pass_rate,
                right readings get through?                     price_coverage, correct_abstain_rate)

The gate fails closed: a missing result, an unknown threshold or a gated metric without a value is
a failure, never a pass.

With the default replay fixtures the "model" answers are hand-written to exercise the guards, so
raw_accuracy says nothing about any real model. Record a real run to measure one.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

from .agent import PriceAgent, Result, Task
from .budget import Budget
from .config import ROOT

DATASET = ROOT / "datasets" / "price_reading"
THRESHOLDS = ROOT / "evals" / "thresholds.json"
RESULTS = ROOT / "evals" / "results"


class EvalError(ValueError):
    """The run cannot be scored: the dataset, the results or the thresholds are not usable."""


@dataclass
class Case:
    id: str
    page: Path
    task: Task
    truth: dict
    about: str

    @property
    def should_write(self) -> bool:
        return self.truth.get("price") is not None or self.truth.get("in_stock") is False


def load_cases(dataset: Path = DATASET) -> list[Case]:
    cases = []
    for line in (dataset / "cases.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        task = Task(case_id=c["id"], phone=c["phone"], variant=c["variant"], ram=c.get("ram"), storage=c.get("storage"),
                    reference_price=c.get("reference_price"), shop=c.get("shop", ""))
        cases.append(Case(c["id"], dataset / c["page"], task, _label(c), c.get("about", "")))
    return cases


def _label(c: dict) -> dict:
    """A label is a whole price with a stock state, a stock-out without a price, or neither."""
    truth = c.get("truth") or {}
    price, stock = truth.get("price"), truth.get("in_stock")
    whole = isinstance(price, int) and not isinstance(price, bool) and price > 0
    if set(truth) != {"price", "in_stock"} or not (stock is True and whole or stock in (False, None) and price is None):
        raise EvalError(f"case {c.get('id')}: unusable label {truth}")
    return truth


def reading_matches(reading: dict | None, truth: dict) -> bool:
    """A reading is right when price and stock both say what the label says. A no-price label leaves
    stock open (the page does not say), so there a reading is right with no price and no stock-out claim."""
    if not reading or reading.get("price") != truth.get("price"):
        return False
    if truth.get("in_stock") is None:
        return reading.get("in_stock") is not False
    return reading.get("in_stock") is truth["in_stock"]


def _rate(num: int, den: int) -> float | None:
    return None if den == 0 else round(num / den, 4)


def pair(cases: list[Case], results: list[Result]) -> list[tuple[Case, Result]]:
    """Each case with its own result, matched by id. Anything but one result per case is an error."""
    if not cases:
        raise EvalError("the dataset has no cases")
    case_ids, result_ids = [c.id for c in cases], [r.case_id for r in results]
    for what, ids in (("case", case_ids), ("result", result_ids)):
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise EvalError(f"duplicate {what} id: {', '.join(twice)}")
    if set(case_ids) != set(result_ids):
        raise EvalError("cases and results do not match: " + ", ".join(sorted(set(case_ids) ^ set(result_ids))))
    by_id = {r.case_id: r for r in results}
    for r in results:
        for key in ("cost_usd", "latency_ms"):
            v = getattr(r, key)
            if v is not None and not math.isfinite(v):
                raise EvalError(f"{r.case_id}: {key} is {v}")
    return [(c, by_id[c.id]) for c in cases]


# What a threshold may gate. Counts are whole numbers, rates lie between 0 and 1.
GATED_COUNTS = {"false_writes"}
GATED_RATES = {"price_coverage", "guard_pass_rate", "correct_abstain_rate", "schema_valid_rate", "first_try_valid_rate",
               "raw_accuracy"}


def metrics(cases: list[Case], results: list[Result]) -> dict:
    rows = pair(cases, results)
    right = {c.id for c, r in rows if reading_matches(r.reading, c.truth)}
    writes = [c for c, r in rows if r.decision == "write"]
    false_writes = [c.id for c in writes if not (c.should_write and c.id in right)]
    priced = [(c, r) for c, r in rows if c.truth.get("price") is not None]
    right_should = [r for c, r in rows if c.should_write and c.id in right]
    no_price = [r for c, r in rows if not c.should_write]
    raw_wrong = [r for c, r in rows if r.reading is not None and c.id not in right]
    reviews = [c for c, r in rows if r.decision == "review"]
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    lat = sorted(r.latency_ms for r in results if r.latency_ms is not None)
    return {
        "cases": len(rows),
        "writes": len(writes),
        "false_writes": len(false_writes),
        "false_write_rate": _rate(len(false_writes), len(writes)),
        "price_labels": len(priced),
        "price_coverage": _rate(sum(1 for c, r in priced if r.decision == "write" and c.id in right), len(priced)),
        "guard_catch_rate": _rate(sum(1 for r in raw_wrong if r.decision != "write"), len(raw_wrong)),
        "guard_pass_rate": _rate(sum(1 for r in right_should if r.decision == "write"), len(right_should)),
        "correct_abstain_rate": _rate(sum(1 for r in no_price if r.decision != "write"), len(no_price)),
        "schema_valid_rate": _rate(sum(1 for r in results if r.valid_json), len(results)),
        "first_try_valid_rate": _rate(sum(1 for r in results if r.valid_json and r.attempts == 1), len(results)),
        "raw_accuracy": _rate(len(right), len(rows)),
        "reviews": len(reviews),
        "reviews_with_right_reading": sum(1 for c in reviews if c.should_write and c.id in right),
        "cost_usd": round(sum(costs), 6) if costs else None,
        "latency_ms_p50": lat[len(lat) // 2] if lat else None,
        "false_write_cases": false_writes,
    }


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def load_thresholds(path: str | Path = THRESHOLDS) -> dict:
    """The gate's rules, checked before any model is called: known names, one or both of min and max,
    numbers that make sense for the metric."""
    try:
        rules = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise EvalError(f"cannot read thresholds: {e}") from e
    if not isinstance(rules, dict) or not rules:
        raise EvalError("thresholds must be a JSON object with at least one rule")
    for key, rule in rules.items():
        if key not in GATED_COUNTS | GATED_RATES:
            raise EvalError(f"unknown threshold {key!r}: use one of {', '.join(sorted(GATED_COUNTS | GATED_RATES))}")
        if not isinstance(rule, dict) or not rule or set(rule) - {"min", "max"}:
            raise EvalError(f"threshold {key!r} needs min or max and nothing else")
        for v in rule.values():
            if not _number(v) or v < 0 or (key in GATED_RATES and v > 1) or (key in GATED_COUNTS and v != int(v)):
                raise EvalError(f"threshold {key!r} has an unusable limit: {v!r}")
    return rules


def gate(m: dict, thresholds: dict) -> list[str]:
    fails = []
    for key, rule in thresholds.items():
        v = m.get(key)
        if not _number(v):
            fails.append(f"{key} has no value")
            continue
        if "min" in rule and v < rule["min"]:
            fails.append(f"{key} {v} < {rule['min']}")
        if "max" in rule and v > rule["max"]:
            fails.append(f"{key} {v} > {rule['max']}")
    return fails


def _fmt(v) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v * 100:.1f}%"
    return str(v)


def report_md(cases: list[Case], results: list[Result], m: dict, thresholds: dict, fails: list[str], source: str) -> str:
    out = ["# Eval report: price reading", "", f"Recordings: {source}", ""]
    if "fixture" in source:
        out += ["The model answers are hand-written fixtures. They test the guards, not a model.", ""]
    out += ["| metric | value | gate |", "| --- | --- | --- |"]
    shown = dict(m)
    shown["false_writes"] = f"{m['false_writes']} of {m['writes']} writes"
    if m["price_coverage"] is not None:
        shown["price_coverage"] = f"{round(m['price_coverage'] * m['price_labels'])} of {m['price_labels']} prices"
    shown["reviews"] = f"{m['reviews']}, {m['reviews_with_right_reading']} with the right reading"
    for key in ("false_writes", "price_coverage", "guard_catch_rate", "guard_pass_rate", "correct_abstain_rate",
                "schema_valid_rate", "first_try_valid_rate", "raw_accuracy", "reviews", "cost_usd", "latency_ms_p50"):
        rule = thresholds.get(key, {})
        limit = (lambda x: str(x)) if key in GATED_COUNTS else (lambda x: f"{x * 100:.1f}%")
        g = " and ".join(sign + " " + limit(rule[k]) for k, sign in (("min", "≥"), ("max", "≤")) if k in rule)
        out.append(f"| {key} | {_fmt(shown.get(key))} | {g} |")
    out += ["", "**Gate: " + ("passed**" if not fails else "FAILED**: " + "; ".join(fails)), "",
            "| case | label | reading | decision | reason | what it tests |", "| --- | --- | --- | --- | --- | --- |"]
    for c, r in pair(cases, results):
        label = "out of stock" if c.truth.get("in_stock") is False else (c.truth.get("price") or "no price")
        rd = r.reading or {}
        reading = "out of stock" if rd.get("in_stock") is False else (rd.get("price") or "no price") if r.reading else "none"
        out.append(f"| {c.id} | {label} | {reading} | {r.decision} | {r.reason or ''} | {c.about} |")
    return "\n".join(out) + "\n"


def run_eval(provider, *, dataset: Path = DATASET, thresholds_path: Path = THRESHOLDS, results_dir: Path | None = None,
             budget: Budget | None = None, source: str = "") -> tuple[dict, list[str], str]:
    thresholds = load_thresholds(thresholds_path)
    cases = load_cases(dataset)
    if not cases:
        raise EvalError("the dataset has no cases")
    agent = PriceAgent(provider, budget or Budget())
    results = [agent.read(c.task, c.page.read_text(encoding="utf-8")) for c in cases]
    m = metrics(cases, results)
    fails = gate(m, thresholds)
    md = report_md(cases, results, m, thresholds, fails, source or provider.name)
    results_dir = Path(results_dir or RESULTS)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "latest.json").write_text(json.dumps({
        "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provider": provider.name, "source": source,
        "metrics": m, "gate_failures": fails, "results": [r.to_dict() for r in results],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (results_dir / "report.md").write_text(md, encoding="utf-8")
    return m, fails, md
