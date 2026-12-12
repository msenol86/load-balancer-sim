"""Core data types of the simulation."""

import math
from enum import StrEnum
from typing import NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field


class SimRequest(BaseModel):
    """A request from requests.csv"""
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)
    request_id: str = Field(min_length=1)
    t: int = Field(ge=0)  # arrival tick
    work_units: int
    mem_mb: int
    seq: int = Field(ge=0)  # row position in requests.csv; used for deterministic tie-breaking


class SimServer(BaseModel):
    """A server in the cluster"""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    id: str = Field(min_length=1)
    cpu_units_per_tick: int = Field(gt=0)
    mem_mb: int = Field(gt=0)
    rate_limit_per_sec: int = Field(ge=0) # 0 is allowed: the server is draining and accepts no new requests.

    def runtime_for(self, request: SimRequest) -> int:
        """Ticks needed to finish `request` when it has this server's full CPU."""
        return math.ceil(request.work_units / self.cpu_units_per_tick) # ceil division EX: 1.5 tick -> 2 tick


class StrategyName(StrEnum):
    FASTEST = "fastest"
    BEST_FIT = "best_fit"
    ROUND_ROBIN = "round_robin"


class SimulationConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    strategy: StrategyName = StrategyName.FASTEST
    
    # Max number of requests allowed to wait in the queue. None = unbounded.
    # 0 means "never queue": a request that cannot start immediately is dropped.
    max_queue_length: int | None = Field(default=None, ge=0)
    
    # Max number of ticks a request may wait before it is dropped. None = no timeout.
    max_wait_ticks: int | None = Field(default=None, ge=0)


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
