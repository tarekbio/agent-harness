# Changelog

## 0.1.0

- Price-reading agent: one model call, one retry for invalid JSON, a verbatim quote required.
- Guards: quote on the visible page, price in the quote and on the page (any grouping, Bangla digits), foreign currency,
  struck-through price, variant in the quote, deviation from the last known price, confidence, stock-out phrase.
- Hidden page text and scripts are dropped before the model sees the page.
- Budget, review queue, recordings with a prompt check, tracing without content.
- Providers: replay (default, offline), OpenRouter, GitHub Copilot SDK with OpenRouter as the model provider.
- 16 labelled pages and an eval gate; CI runs tests and evals on every push.
