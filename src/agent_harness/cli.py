"""Command line: `agent-harness eval | read | review`."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import tracing
from .agent import PriceAgent, Task
from .budget import Budget
from .config import load_settings
from .evals import DATASET, THRESHOLDS, run_eval
from .providers import DEFAULT_REPLAY, ProviderError, make_provider
from .review import ReviewQueue


def _provider(args):
    settings = load_settings(provider=args.provider)
    if settings.provider != "replay" and not settings.openrouter_api_key:
        sys.exit(f"provider {settings.provider!r} needs OPENROUTER_API_KEY (copy .env.example to .env)")
    try:
        provider = make_provider(settings, replay_dir=args.replay_dir, record_dir=getattr(args, "record", None))
    except ProviderError as e:
        sys.exit(str(e))
    if settings.provider == "replay":
        source = _replay_source(Path(args.replay_dir or DEFAULT_REPLAY))
    else:
        source = f"{settings.provider}:{settings.copilot_model or settings.openrouter_model}"
    return settings, provider, source


def _replay_source(directory: Path) -> str:
    for f in sorted(directory.glob("*.json")):
        return f"{directory.name} ({json.loads(f.read_text(encoding='utf-8')).get('source', 'unknown')})"
    return directory.name


def _budget(settings, provider) -> Budget:
    if not getattr(provider, "dollar_limit", True):
        print(f"{provider.name}: call limit only, no dollar limit. This provider does not report what a request costs.",
              file=sys.stderr)
    return Budget(settings.max_calls, settings.max_usd, settings.reserve_usd)


def _print_spend(provider, budget: Budget) -> None:
    if not getattr(provider, "offline", False):
        print(f"Spend: {budget.summary()}", file=sys.stderr)


def cmd_eval(args) -> int:
    settings, provider, source = _provider(args)
    try:
        budget = _budget(settings, provider)
        _, fails, md = run_eval(provider, budget=budget, source=source,
                                dataset=Path(args.dataset), thresholds_path=Path(args.thresholds))
    except (OSError, KeyError, ValueError) as e:  # EvalError, or a dataset that cannot be read
        print(f"Gate: FAILED: {e}", file=sys.stderr)
        return 1
    print(md)
    _print_spend(provider, budget)
    tracing.flush()
    return 1 if fails else 0


def cmd_read(args) -> int:
    settings, provider, _ = _provider(args)
    html = Path(args.html).read_text(encoding="utf-8")
    task = Task(case_id=args.case_id or Path(args.html).stem, phone=args.phone, variant=args.variant, ram=args.ram,
                storage=args.storage, reference_price=args.reference, shop=args.shop)
    budget = _budget(settings, provider)
    res = PriceAgent(provider, budget).read(task, html)
    if res.decision == "review" and args.queue:
        res_id = ReviewQueue(args.queue).add(asdict(task), res.reading or {}, res.reason or "")
        print(f"queued for review as {res_id}", file=sys.stderr)
    print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    _print_spend(provider, budget)
    tracing.flush()
    return 0


def cmd_review(args) -> int:
    q = ReviewQueue(args.queue)
    if args.action == "list":
        for i in q.list(None if args.all else "open"):
            r = i["reading"]
            print(f"{i['id']}  {i['status']:8}  {i['task'].get('phone')} {i['task'].get('variant')}  "
                  f"price={r.get('price')}  reason={i['reason']}")
        return 0
    if not args.id:
        sys.exit("give the item id")
    try:
        item = q.decide(args.id, approve=args.action == "approve", note=args.note or "")
    except (KeyError, ValueError) as e:
        sys.exit(f"cannot {args.action} {args.id}: {e}")
    print(f"{item['id']} {item['status']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agent-harness", description="Model proposes, code decides: a price-reading agent with guards and evals.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def provider_args(sp):
        sp.add_argument("--provider", choices=["replay", "openrouter", "copilot"], help="default: HARNESS_PROVIDER or replay")
        sp.add_argument("--replay-dir", help="recordings to replay (default recordings/replay)")

    e = sub.add_parser("eval", help="run the labelled cases and gate on evals/thresholds.json")
    provider_args(e)
    e.add_argument("--record", metavar="DIR", help="save every model reply to DIR so the run can be replayed")
    e.add_argument("--dataset", default=str(DATASET), help="folder with cases.jsonl and its pages")
    e.add_argument("--thresholds", default=str(THRESHOLDS), help="JSON file with the gate's limits")
    e.set_defaults(fn=cmd_eval)

    r = sub.add_parser("read", help="read one phone's price from a saved HTML page")
    provider_args(r)
    r.add_argument("html")
    r.add_argument("--phone", required=True)
    r.add_argument("--variant", required=True, help='as written on shop pages, e.g. "8GB/256GB"')
    r.add_argument("--ram", type=int)
    r.add_argument("--storage", type=int)
    r.add_argument("--reference", type=float, help="last known price, for the deviation guard")
    r.add_argument("--shop", default="")
    r.add_argument("--case-id")
    r.add_argument("--queue", help="add a review decision to this queue file, e.g. data/review.jsonl")
    r.set_defaults(fn=cmd_read)

    v = sub.add_parser("review", help="list, approve or reject queued readings")
    v.add_argument("action", choices=["list", "approve", "reject"])
    v.add_argument("id", nargs="?")
    v.add_argument("--note")
    v.add_argument("--all", action="store_true", help="list decided items too")
    v.add_argument("--queue", default="data/review.jsonl")
    v.set_defaults(fn=cmd_review)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
