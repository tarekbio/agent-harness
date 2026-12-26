# Changelog

## Unreleased

- The eval gate fails closed. It used to pass with an empty dataset, a misspelt threshold, a missing result or a model
  that never reads a price, because it skipped metrics that had no value.
- Results are matched to cases by id, not by position.
- Wrong writes are gated as a whole number (zero) and shown as "0 of 7 writes". The old limit of 0.5% was divided by all
  cases, so it could not mean what it said.
- New `price_coverage`: the readable prices that were stored correctly. A wrong price that went to review no longer
  looks like a success.
- `agent-harness eval` takes `--dataset` and `--thresholds`.

## 0.1.0

- Price-reading agent: one model call, one retry for invalid JSON, a verbatim quote required.
- Guards: quote on the visible page, price in the quote and on the page (any grouping, Bangla digits), foreign currency,
  struck-through price, variant in the quote, deviation from the last known price, confidence, stock-out phrase.
- Hidden page text and scripts are dropped before the model sees the page.
- Budget, review queue, recordings with a prompt check, tracing without content.
- Providers: replay (default, offline), OpenRouter, GitHub Copilot SDK with OpenRouter as the model provider.
- 16 labelled pages and an eval gate; CI runs tests and evals on every push.
