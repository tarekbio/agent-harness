"""Spend limits for one run.

Every request to a model takes its own reservation before it is sent and settles it once afterwards.
Money is counted in whole micro-dollars, so sums are exact.

What the dollar limit promises: a request is only sent while everything spent and everything still
held fits. A single request can cost more than was held for it. Then nothing new is sent, and the
total is over the limit by at most what the requests already on their way cost above their holds.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field

MICRO = 1_000_000


class BudgetExceeded(RuntimeError):
    pass


def _micro(usd: float) -> int:
    return math.ceil(round(usd * MICRO, 3))  # round up, but not because of float noise


def _known(usd) -> bool:
    return isinstance(usd, (int, float)) and not isinstance(usd, bool) and 0 <= usd < 1e6  # NaN fails both


@dataclass
class Budget:
    max_calls: int = 100
    max_usd: float = 0.50
    reserve_usd: float = 0.002  # held for one request until its cost is known
    calls: int = 0
    stopped: str = ""           # why no further request may start
    _billed: int = 0
    _estimated: int = 0
    _held: dict[int, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if not _known(self.max_usd) or not _known(self.reserve_usd) or self.reserve_usd == 0 or self.max_calls < 0:
            raise ValueError("a budget needs finite limits and a reservation above zero")

    @property
    def billed_usd(self) -> float:
        """What providers reported."""
        return self._billed / MICRO

    @property
    def estimated_usd(self) -> float:
        """Requests whose cost nobody reported, counted at their full reservation. Not a bill."""
        return self._estimated / MICRO

    @property
    def held_usd(self) -> float:
        with self._lock:
            return sum(self._held.values()) / MICRO

    def reserve(self) -> int:
        """Hold the cost of one request. Returns the reservation, to be settled once."""
        with self._lock:
            if self.stopped:
                raise BudgetExceeded(self.stopped)
            if self.calls >= self.max_calls:
                raise BudgetExceeded(f"call limit {self.max_calls} reached")
            hold = _micro(self.reserve_usd)
            if self._billed + self._estimated + sum(self._held.values()) + hold > _micro(self.max_usd):
                raise BudgetExceeded(f"spend limit ${self.max_usd:.2f} reached")
            self.calls += 1
            self._held[self.calls] = hold
            return self.calls

    def settle(self, reservation: int, usd: float | None) -> None:
        """Replace the hold with the cost. Settling the same reservation again changes nothing."""
        with self._lock:
            hold = self._held.pop(reservation, None)
            if hold is None:
                return
            if not _known(usd):
                self._estimated += hold
                return
            cost = _micro(usd)
            self._billed += cost
            if cost > hold:
                self.stopped = f"a request cost ${usd:.4f}, more than the ${self.reserve_usd:.4f} held for it"

    def summary(self) -> str:
        text = f"{self.calls} of {self.max_calls} requests, ${self.billed_usd:.4f} reported"
        if self._estimated:
            text += f", ${self.estimated_usd:.4f} estimated for requests without a reported cost"
        return text + f", limit ${self.max_usd:.2f}" + (f". Stopped: {self.stopped}" if self.stopped else "")
