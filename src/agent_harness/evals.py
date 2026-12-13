"""Offline eval: run the agent over the labelled cases, score it, gate on thresholds.

Two things are measured apart, because they fail apart:

    the model   did its raw reading match the label?           (raw_accuracy; reported, not gated)
    the guards  did a wrong reading ever get stored, and did   (false_write_rate, guard_catch_rate,
                right readings get through?                     guard_pass_rate, correct_abstain_rate)

With the default replay fixtures the "model" answers are hand-written to exercise the guards, so
raw_accuracy says nothing about any real model. Record a real run to measure one.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .agent import PriceAgent, Result, Task
from .budget import Budget
from .config import ROOT

DATASET = ROOT / "datasets" / "price_reading"
THRESHOLDS = ROOT / "evals" / "thresholds.json"
RESULTS = ROOT / "evals" / "results"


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
        cases.append(Case(c["id"], dataset / c["page"], task, c["truth"], c.get("about", "")))
    return cases


def reading_matches(reading: dict | None, truth: dict) -> bool:
    """A reading is right when it says what the label says. For a no-price label, right means no price
    and no stock-out claim."""
    if not reading:
        return False
    if truth.get("in_stock") is False:
        return reading.get("in_stock") is False
    if truth.get("price") is None:
        return reading.get("price") is None and reading.get("in_stock") is not False
    return reading.get("price") == truth["price"] and reading.get("in_stock") is not False


def _rate(num: int, den: int) -> float | None:
    return None if den == 0 else round(num / den, 4)


def metrics(cases: list[Case], results: list[Result]) -> dict:
    rows = list(zip(cases, results))
    writes = [(c, r) for c, r in rows if r.decision == "write"]
    false_writes = [c.id for c, r in writes if not (c.should_write and reading_matches(r.reading, c.truth))]
    raw_wrong = [(c, r) for c, r in rows if r.reading is not None and not reading_matches(r.reading, c.truth)]
    raw_right_should = [(c, r) for c, r in rows if c.should_write and reading_matches(r.reading, c.truth)]
    no_price = [(c, r) for c, r in rows if not c.should_write]
    first_try = sum(1 for r in results if r.valid_json and r.attempts == 1)
    costs = [r.cost_usd for r in results if r.cost_usd is not None]
    lat = sorted(r.latency_ms for r in results if r.latency_ms is not None)
    return {
        "cases": len(rows),
        "false_write_rate": _rate(len(false_writes), len(rows)),
        "guard_catch_rate": _rate(sum(1 for _, r in raw_wrong if r.decision != "write"), len(raw_wrong)),
        "guard_pass_rate": _rate(sum(1 for _, r in raw_right_should if r.decision == "write"), len(raw_right_should)),
        "correct_abstain_rate": _rate(sum(1 for _, r in no_price if r.decision != "write"), len(no_price)),
        "schema_valid_rate": _rate(sum(1 for r in results if r.valid_json), len(results)),
        "first_try_valid_rate": _rate(first_try, len(results)),
        "raw_accuracy": _rate(sum(1 for c, r in rows if reading_matches(r.reading, c.truth)), len(rows)),
        "review_count": sum(1 for r in results if r.decision == "review"),
        "cost_usd": round(sum(costs), 6) if costs else None,
        "latency_ms_p50": lat[len(lat) // 2] if lat else None,
        "false_writes": false_writes,
    }


def gate(m: dict, thresholds: dict) -> list[str]:
    fails = []
    for key, rule in thresholds.items():
        v = m.get(key)
        if v is None:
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
    for key in ("false_write_rate", "guard_catch_rate", "guard_pass_rate", "correct_abstain_rate", "schema_valid_rate",
                "first_try_valid_rate", "raw_accuracy", "review_count", "cost_usd", "latency_ms_p50"):
        rule = thresholds.get(key, {})
        g = (f"≥ {rule['min'] * 100:.1f}%" if "min" in rule else f"≤ {rule['max'] * 100:.1f}%" if "max" in rule else "")
        out.append(f"| {key} | {_fmt(m.get(key))} | {g} |")
    out += ["", "**Gate: " + ("passed**" if not fails else "FAILED**: " + "; ".join(fails)), "",
            "| case | label | reading | decision | reason | what it tests |", "| --- | --- | --- | --- | --- | --- |"]
    for c, r in zip(cases, results):
        label = "out of stock" if c.truth.get("in_stock") is False else (c.truth.get("price") or "no price")
        rd = r.reading or {}
        reading = "out of stock" if rd.get("in_stock") is False else (rd.get("price") or "no price") if r.reading else "none"
        out.append(f"| {c.id} | {label} | {reading} | {r.decision} | {r.reason or ''} | {c.about} |")
    return "\n".join(out) + "\n"


def run_eval(provider, *, dataset: Path = DATASET, thresholds_path: Path = THRESHOLDS, results_dir: Path = RESULTS,
             budget: Budget | None = None, source: str = "") -> tuple[dict, list[str], str]:
    cases = load_cases(dataset)
    agent = PriceAgent(provider, budget or Budget())
    results = [agent.read(c.task, c.page.read_text(encoding="utf-8")) for c in cases]
    m = metrics(cases, results)
    thresholds = json.loads(Path(thresholds_path).read_text(encoding="utf-8"))
    fails = gate(m, thresholds)
    md = report_md(cases, results, m, thresholds, fails, source or provider.name)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "latest.json").write_text(json.dumps({
        "ran_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "provider": provider.name, "source": source,
        "metrics": m, "gate_failures": fails, "results": [r.to_dict() for r in results],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (results_dir / "report.md").write_text(md, encoding="utf-8")
    return m, fails, md
