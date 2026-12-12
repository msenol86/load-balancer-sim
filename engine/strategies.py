"""SimServer selection strategies.

A strategy picks one server for a request from a list of candidates.
Every candidate is already known to be able to start the request right now
(idle, enough memory, rate limit not reached). Ties are always broken by
server id, so the choice is deterministic.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence

from .models import SimRequest, SimServer, StrategyName


class Strategy(ABC):
    """Base class for all server selection strategies."""

    @abstractmethod
    def choose(self, request: SimRequest, candidates: Sequence[SimServer]) -> SimServer:
        """Return one server from `candidates` (never empty) for `request`."""


class Fastest(Strategy):
    """Pick the server that finishes the request soonest (highest CPU)."""

    def choose(self, request: SimRequest, candidates: Sequence[SimServer]) -> SimServer:
        return min(candidates, key=lambda s: (s.runtime_for(request), s.id))


class BestFit(Strategy):
    """Pick the server with the least memory that still fits the request.

    Keeps large servers free for large requests.
    """

    def choose(self, request: SimRequest, candidates: Sequence[SimServer]) -> SimServer:
        return min(candidates, key=lambda s: (s.mem_mb, s.runtime_for(request), s.id))


class RoundRobin(Strategy):
    """Rotate through servers in id order, skipping servers that can't take the request."""

    def __init__(self, servers: Sequence[SimServer]) -> None:
        self._order: list[str] = sorted(s.id for s in servers)
        self._next = 0

    def choose(self, request: SimRequest, candidates: Sequence[SimServer]) -> SimServer:
        by_candidate_ids: dict[str, SimServer] = {s.id: s for s in candidates}
        n = len(self._order)
        for offset in range(n):
            index = (self._next + offset) % n
            server_id = self._order[index]
            if server_id in by_candidate_ids:
                self._next = (index + 1) % n
                return by_candidate_ids[server_id]
        raise ValueError("RoundRobin.choose called without candidates")


STRATEGIES = [strategy.value for strategy in StrategyName]  # for the CLI's --strategy choices


def make_strategy(name: StrategyName, servers: Sequence[SimServer]) -> Strategy:
    if name == StrategyName.FASTEST:
        return Fastest()
    if name == StrategyName.BEST_FIT:
        return BestFit()
    if name == StrategyName.ROUND_ROBIN:
        return RoundRobin(servers)
    raise ValueError(f"Unknown strategy '{name}'. Available: {', '.join(STRATEGIES)}")
