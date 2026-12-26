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
- The price must be the only selling price in taka that the page offers for the asked phone and variant. Sixteen of the
  33 new fixtures are readings that 0.1.0 would have stored and should not: the other RAM size, a sibling phone, an instalment
  total, a rumoured price, another currency, a price from a comment, "not out of stock" read as sold out.
- The main heading must name exactly the asked phone. "Pixel 9 Pro XL" is not a "Pixel 9 Pro".
- A page that contradicts the answer on stock stops it. Unknown stock goes to review.
- Every safety check runs before review, so a reading that fails one is no longer sent to a person.
- The model's answer is taken as it is or not at all: no rounding, clamping or defaults. New decision `invalid`.
- Broken structured data (`null`, `{"@graph": null}`, a null offer) no longer stops a run.
- The budget holds under threads. `reserve()` used to check the limit without recording what it had let through, so 100
  requests could start where five fitted. A provider that reports no cost no longer counts as free, every HTTP retry
  takes its own reservation and a request above its hold stops the run. New `HARNESS_RESERVE_USD`.
- Providers send one request per call. Retrying moved into the agent, where the budget can see it.
- The review queue loses nothing when several processes add or decide at once: a lock around each change and an atomic
  replace of the file. Eight writers adding 200 items used to keep a handful.
- The default call limit is 100, because the dataset has 49 cases. The dollar limit is unchanged.

## 0.1.0

- Price-reading agent: one model call, one retry for invalid JSON, a verbatim quote required.
- Guards: quote on the visible page, price in the quote and on the page (any grouping, Bangla digits), foreign currency,
  struck-through price, variant in the quote, deviation from the last known price, confidence, stock-out phrase.
- Hidden page text and scripts are dropped before the model sees the page.
- Budget, review queue, recordings with a prompt check, tracing without content.
- Providers: replay (default, offline), OpenRouter, GitHub Copilot SDK with OpenRouter as the model provider.
- 16 labelled pages and an eval gate; CI runs tests and evals on every push.
