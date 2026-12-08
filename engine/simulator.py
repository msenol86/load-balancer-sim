"""Deterministic, tick-based load balancer simulation.

Execution model (matches the provided validate_run.py):
  - A server runs at most one request at a time, with its full CPU.
  - A request started at tick t on server s finishes at
    t + ceil(work_units / s.cpu_units_per_tick).
  - Memory: a request can only run on a server with mem_mb >= request.mem_mb.
  - Rate limit: at most rate_limit_per_sec REQUEST_STARTED events per server per tick.

Order of processing inside one tick t (this is also the event order in run.jsonl):
  1. FINISHED  - requests whose finish time is t release their server
                 (in server id order).
  2. ARRIVED   - requests with arrival t are read in requests.csv order.
                 Invalid requests and requests no server can ever fit are dropped here.
  3. TIMEOUT   - queued requests that have waited more than max_wait_ticks are dropped.
  4. STARTED   - the queue is scanned in FIFO order (arrival tick, then csv order).
                 Each request goes to the server picked by the strategy among all
                 servers that can start it now. A request that can't start stays in
                 the queue; later requests may still start (no head-of-line blocking).
  5. QUEUE_FULL - if more than max_queue_length requests are still waiting, the
                 newest ones are dropped.
"""

import math
from collections import deque
from collections.abc import Sequence

from .models import DropReason, EventType, Request, Server, SimulationConfig
from .strategies import make_strategy


def simulate(
    servers: Sequence[Server],
    requests: Sequence[Request],
    config: SimulationConfig | None = None,
) -> list[dict]:
    """Run the simulation and return the list of events (in run.jsonl order)."""
    config = config or SimulationConfig()
    if not servers:
        raise ValueError("At least one server is required")

    servers_by_id = sorted(servers, key=lambda s: s.id)
    strategy = make_strategy(config.strategy, servers_by_id)
    max_server_mem = max(s.mem_mb for s in servers)

    pending = deque(sorted(requests, key=lambda r: (r.arrival_t, r.seq)))
    queue: list[Request] = []
    running: dict[str, tuple[Request, int]] = {}  # server_id -> (request, finish tick)
    events: list[dict] = []

    def emit(
        t: int,
        event: EventType,
        request: Request,
        server_id: str | None = None,
        reason: DropReason | None = None,
    ) -> None:
        ev = {"t": t, "event": event, "request_id": request.id}
        if server_id is not None:
            ev["server_id"] = server_id
        if reason is not None:
            ev["reason"] = reason
        events.append(ev)

    t = pending[0].arrival_t if pending else 0
    while pending or queue or running:
        # 1. Finish requests
        for server_id in sorted(running):
            request, finish_t = running[server_id]
            if finish_t == t:
                emit(t, EventType.FINISHED,request, server_id)
                del running[server_id]

        # 2. Arrivals
        while pending and pending[0].arrival_t == t:
            request = pending.popleft()
            emit(t, EventType.ARRIVED,request)
            if request.work_units <= 0 or request.mem_mb < 0:
                emit(t, EventType.DROPPED,request, reason=DropReason.INVALID)
            elif request.mem_mb > max_server_mem:
                emit(t, EventType.DROPPED,request, reason=DropReason.NO_FIT)
            else:
                queue.append(request)

        # 3. Timeouts
        if config.max_wait_ticks is not None:
            waiting = []
            for request in queue:
                if t - request.arrival_t > config.max_wait_ticks:
                    emit(t, EventType.DROPPED,request, reason=DropReason.TIMEOUT)
                else:
                    waiting.append(request)
            queue = waiting

        # 4. Start requests
        starts: dict[str, int] = {}
        waiting = []
        for request in queue:
            candidates = [
                s
                for s in servers_by_id
                if s.id not in running
                and s.mem_mb >= request.mem_mb
                and starts.get(s.id, 0) < s.rate_limit_per_sec
            ]
            if not candidates:
                waiting.append(request)
                continue
            server = strategy.choose(request, candidates)
            starts[server.id] = starts.get(server.id, 0) + 1
            running[server.id] = (request, t + server.runtime_for(request))
            emit(t, EventType.STARTED,request, server.id)
        queue = waiting

        # 5. Queue limit: drop the newest waiting requests
        if config.max_queue_length is not None:
            while len(queue) > config.max_queue_length:
                emit(t, EventType.DROPPED,queue.pop(), reason=DropReason.QUEUE_FULL)

        # Advance time. With an empty queue nothing can happen before the next
        # arrival or finish, so jump straight there.
        if queue:
            t += 1
        else:
            next_times = [f for _, f in running.values()]
            if pending:
                next_times.append(pending[0].arrival_t)
            if not next_times:
                break
            t = min(next_times)

    return events


def summarize(requests: Sequence[Request], events: Sequence[dict]) -> dict:
    """Summary metrics for a finished run."""
    arrival = {r.id: r.arrival_t for r in requests}
    waits = sorted(e["t"] - arrival[e["request_id"]] for e in events if e["event"] == EventType.STARTED)

    def count(event: EventType) -> int:
        return sum(1 for e in events if e["event"] == event)

    def percentile(p: float) -> int | None:
        # Same nearest-rank formula as validate_run.py
        if not waits:
            return None
        index = max(0, min(len(waits) - 1, math.ceil(p * len(waits)) - 1))
        return waits[index]

    return {
        "total_requests": len(requests),
        "started": count(EventType.STARTED),
        "finished": count(EventType.FINISHED),
        "dropped": count(EventType.DROPPED),
        "avg_wait_ticks": sum(waits) / len(waits) if waits else None,
        "p50_wait_ticks": percentile(0.50),
        "p95_wait_ticks": percentile(0.95),
        "max_wait_ticks": waits[-1] if waits else None,
        "makespan_ticks": max((e["t"] for e in events), default=0),
    }
