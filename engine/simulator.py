"""Deterministic, tick-based load balancer simulation.

Execution model (matches the provided validate_run.py):
  - A server runs at most one request at a time, with its full CPU.
  - A request started at tick t on server s finishes at
    t + ceil(work_units / s.cpu_units_per_tick).
  - Memory: a request can only run on a server with mem_mb >= request.mem_mb.
  - Rate limit: at most rate_limit_per_sec REQUEST_STARTED events per server per tick.
    A server with rate_limit_per_sec = 0 is "draining": it never starts a request.

Order of processing inside one tick t (this is also the event order in run.jsonl):
  1. FINISHED  - requests whose finish time is t release their server
                 (in server id order).
  2. ARRIVED   - requests with arrival t are read in requests.csv order.
                 Invalid requests and requests no non-draining server can fit
                 are dropped here.
  3. TIMEOUT   - queued requests that have waited more than max_wait_ticks are dropped.
  4. STARTED   - the queue is scanned in FIFO order (arrival tick, then csv order).
                 Each request goes to the server picked by the strategy among all
                 servers that can start it now. A request that can't start stays in
                 the queue; later requests may still start (no head-of-line blocking).
  5. QUEUE_FULL - if more than max_queue_length requests are still waiting, the
                 newest ones are dropped.

Each step is a separate function. A step never changes the values it is given:
it returns new values plus the events it produced.
"""

import logging
import math
from collections import Counter
from collections.abc import Sequence
from itertools import groupby
from typing import NamedTuple

from .models import DropReason, Event, EventType, SimRequest, SimServer, SimulationConfig
from .strategies import Strategy, make_strategy

logger = logging.getLogger(__name__)


class RunningJob(NamedTuple):
    """A request currently running on a server."""
    request: SimRequest
    finish_t: int  # tick at which it finishes


type RunningMap = dict[str, RunningJob]  # server_id -> the request running on it


def simulate(
    servers: Sequence[SimServer],
    requests: Sequence[SimRequest],
    config: SimulationConfig | None = None,
) -> list[Event]:
    """Run the simulation and return the list of events (in run.jsonl order)."""
    config = config or SimulationConfig()
    if not servers:
        raise ValueError("At least one server is required")

    servers = sorted(servers, key=lambda s: s.id)
    strategy: Strategy = make_strategy(config.strategy, servers)
    warn_about_draining_servers(servers)
    accepting_servers = [s for s in servers if s.rate_limit_per_sec > 0]
    arrivals = group_by_arrival(requests)
    arrival_ticks = sorted(arrivals.keys())

    queue: list[SimRequest] = []
    running: RunningMap = {}
    events: list[Event] = []
    t = arrival_ticks[0] if arrival_ticks else None
    while t is not None:
        running, finished = finish_requests(running, t)
        accepted, arrived = admit_arrivals(arrived=arrivals.get(t, []), t=t, accepting_servers=accepting_servers)
        queue, timed_out = drop_timeouts(queue + accepted, t, config.max_wait_ticks)
        queue, running, started = start_requests(queue, running, servers, strategy, t)
        queue, overflowed = enforce_queue_limit(queue, config.max_queue_length, t)
        events += finished + arrived + timed_out + started + overflowed
        t = next_tick(t, queue, running, next_arrival(arrival_ticks, t))
    return events


# --- Tick steps -------------------------------------------------------------


def finish_requests(running: RunningMap, t: int) -> tuple[RunningMap, list[Event]]:
    """Step 1: release servers whose request finishes at tick t (in server id order)."""
    events: list[Event] = []
    still_running: RunningMap = {}
    for server_id, job in sorted(running.items()):
        if job.finish_t == t:
            events.append(make_event(t, EventType.FINISHED, job.request, server_id))
        else:
            still_running[server_id] = job
    
    return still_running, events


def admit_arrivals(
    arrived: Sequence[SimRequest], t: int, accepting_servers: Sequence[SimServer]
) -> tuple[list[SimRequest], list[Event]]:
    """Step 2: record arrivals; return the requests that may enter the queue."""
    accepted: list[SimRequest] = []
    events: list[Event] = []
    for request in arrived:
        events.append(make_event(t, EventType.ARRIVED, request))
        reason = rejection_reason(request, accepting_servers)
        if reason is None:
            accepted.append(request)
        else:
            events.append(make_event(t, EventType.DROPPED, request, reason=reason))
    return accepted, events


def drop_timeouts(
    queue: Sequence[SimRequest], t: int, max_wait_ticks: int | None
) -> tuple[list[SimRequest], list[Event]]:
    """Step 3: drop requests that have waited longer than max_wait_ticks."""
    if max_wait_ticks is None:
        return list(queue), []

    events: list[Event] = []
    waiting: list[SimRequest] = []
    for request in queue:
        if t - request.arrival_t > max_wait_ticks:
            events.append(make_event(t, EventType.DROPPED, request, reason=DropReason.TIMEOUT))
        else:
            waiting.append(request)

    return waiting, events


def start_requests(
    queue: Sequence[SimRequest],
    running: RunningMap,
    servers: Sequence[SimServer],
    strategy: Strategy,
    t: int,
) -> tuple[list[SimRequest], RunningMap, list[Event]]:
    """Step 4: start as many queued requests as possible, in FIFO order."""
    running = running.copy()
    start_counter: Counter[str] = Counter()  # REQUEST_STARTED count per server in this tick
    waiting: list[SimRequest] = []
    events: list[Event] = []
    for request in queue:
        candidates = [s for s in servers if can_start(s, request, running, start_counter)]
        if not candidates:
            waiting.append(request)
            continue
        selected_server = strategy.choose(request, candidates)
        start_counter[selected_server.id] += 1
        running[selected_server.id] = RunningJob(request, finish_t=t + selected_server.runtime_for(request))
        events.append(make_event(t, EventType.STARTED, request, selected_server.id))
    return waiting, running, events


def enforce_queue_limit(
    queue: Sequence[SimRequest], max_queue_length: int | None, t: int
) -> tuple[list[SimRequest], list[Event]]:
    """Step 5: drop the newest waiting requests beyond max_queue_length."""
    if max_queue_length is None or len(queue) <= max_queue_length:
        return list(queue), []

    kept: list[SimRequest] = []
    events: list[Event] = []
    for position, sim_request in enumerate(queue):
        if position >= max_queue_length:
            events.append(make_event(t, EventType.DROPPED, sim_request, reason=DropReason.QUEUE_FULL))
        else:
            kept.append(sim_request)

    return kept, events



def next_tick(t: int, queue: Sequence[SimRequest], running: RunningMap, next_arrival_t: int | None) -> int | None:
    """Return the next tick to simulate, or None when everything is done.

    - Requests are waiting: go to the next tick (t + 1).
    - Nothing is waiting: skip the empty ticks and go straight to the next
      finish or arrival, whichever comes first.
    """
    if queue:
        return t + 1

    upcoming = [job.finish_t for job in running.values()]
    if next_arrival_t is not None:
        upcoming.append(next_arrival_t)
    return min(upcoming, default=None)


# --- Helpers ----------------------------------------------------------------


def group_by_arrival(requests: Sequence[SimRequest]) -> dict[int, list[SimRequest]]:
    """Requests grouped by arrival tick, each group in requests.csv order."""
    ordered = sorted(requests, key=lambda r: (r.arrival_t, r.seq))
    return {t: list(group) for t, group in groupby(ordered, key=lambda r: r.arrival_t)}


def next_arrival(arrival_ticks: Sequence[int], t: int) -> int | None:
    """First arrival tick after t (arrival_ticks must be sorted)."""
    for tick in arrival_ticks:
        if tick > t:
            return tick

    return None


def rejection_reason(request: SimRequest, accepting_servers: Sequence[SimServer]) -> DropReason | None:
    """Why a request must be dropped on arrival, or None if it may be queued.

    `accepting_servers` excludes draining servers (rate limit 0): they never start
    a request, so a request that only fits on them would wait forever.
    """
    if request.work_units <= 0 or request.mem_mb < 0:
        return DropReason.INVALID
    if not any(server.mem_mb >= request.mem_mb for server in accepting_servers):
        return DropReason.NO_FIT
    return None


def warn_about_draining_servers(servers: Sequence[SimServer]) -> None:
    """Log a warning for each server with rate_limit_per_sec = 0."""
    for server in servers:
        if server.rate_limit_per_sec == 0:
            logger.warning(
                "Server '%s' is in draining mode (rate_limit_per_sec = 0): it accepts no new "
                "requests; requests already running on it still finish.",
                server.id,
            )


def can_start(server: SimServer, request: SimRequest, running: RunningMap, starts: Counter[str]) -> bool:
    """Whether `server` can start `request` right now."""
    return (
        server.id not in running
        and server.mem_mb >= request.mem_mb
        and starts[server.id] < server.rate_limit_per_sec
    )


def make_event(
    t: int,
    event: EventType,
    request: SimRequest,
    server_id: str | None = None,
    reason: DropReason | None = None,
) -> Event:
    """One run.jsonl line. server_id and reason are only included when given."""
    ev: Event = {"t": t, "event": event, "request_id": request.id}
    if server_id is not None:
        ev["server_id"] = server_id
    if reason is not None:
        ev["reason"] = reason
    return ev


# --- Metrics ----------------------------------------------------------------


def summarize(requests: Sequence[SimRequest], events: Sequence[Event]) -> dict:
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
