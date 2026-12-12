"""Core data types of the simulation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import NotRequired, TypedDict


@dataclass(frozen=True)
class SimRequest:
    id: str
    arrival_t: int
    work_units: int
    mem_mb: int
    seq: int  # row position in requests.csv; used for deterministic tie-breaking


@dataclass(frozen=True)
class SimServer:
    id: str
    cpu_units_per_tick: int
    mem_mb: int
    rate_limit_per_sec: int  # max REQUEST_STARTED events per tick (1 tick = 1 second); 0 = draining

    def runtime_for(self, request: SimRequest) -> int:
        """Ticks needed to finish `request` when it has this server's full CPU."""
        return -(-request.work_units // self.cpu_units_per_tick)  # ceil division


@dataclass(frozen=True)
class SimulationConfig:
    # Name of the server selection strategy (see engine/strategies.py).
    strategy: str = "fastest"
    # Max number of requests allowed to wait in the queue. None = unbounded.
    # 0 means "never queue": a request that cannot start immediately is dropped.
    max_queue_length: int | None = None
    # Max number of ticks a request may wait before it is dropped. None = no timeout.
    max_wait_ticks: int | None = None


class EventType(StrEnum):
    """Event names written to run.jsonl."""

    ARRIVED = "REQUEST_ARRIVED"
    STARTED = "REQUEST_STARTED"
    FINISHED = "REQUEST_FINISHED"
    DROPPED = "REQUEST_DROPPED"


class DropReason(StrEnum):
    """Reasons attached to REQUEST_DROPPED events."""

    INVALID = "invalid_request"   # work_units <= 0 or mem_mb < 0
    NO_FIT = "no_server_fits"     # no server that accepts requests has enough memory
    TIMEOUT = "timeout"           # waited longer than max_wait_ticks
    QUEUE_FULL = "queue_full"     # queue already holds max_queue_length requests


class Event(TypedDict):
    """One line of run.jsonl."""

    t: int
    event: EventType
    request_id: str
    server_id: NotRequired[str]       # only on STARTED and FINISHED
    reason: NotRequired[DropReason]   # only on DROPPED
