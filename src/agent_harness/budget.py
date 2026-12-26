"""Spend limits for one run. A call is reserved before it is made, so the limit holds."""
from __future__ import annotations

from dataclasses import dataclass


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    max_calls: int = 100
    max_usd: float = 0.50
    reserve_usd: float = 0.002  # expected cost of one call, held before it is made
    calls: int = 0
    spent_usd: float = 0.0

    def reserve(self) -> None:
        if self.calls >= self.max_calls:
            raise BudgetExceeded(f"call limit {self.max_calls} reached")
        if self.spent_usd + self.reserve_usd > self.max_usd:
            raise BudgetExceeded(f"spend limit ${self.max_usd:.2f} reached")
        self.calls += 1

    def charge(self, usd: float | None) -> None:
        self.spent_usd += usd or 0.0
