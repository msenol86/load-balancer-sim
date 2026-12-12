"""Request and response bodies of the API.

These are data models for the HTTP interface only. The domain models the simulation works with
(SimServer, SimRequest, ...) live in engine/models.py.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: Literal["ok"]


class UpdateSimServer(BaseModel):
    """
    The rules repeat SimServer's on purpose: the two models are independent.
    """

    model_config = ConfigDict(frozen=True)

    cpu_units_per_tick: int = Field(gt=0)
    mem_mb: int = Field(gt=0)
    rate_limit_per_sec: int = Field(ge=0)  # 0 is allowed: the server is draining and accepts no new requests.


class SimulationSummary(BaseModel):
    """Response of POST /simulations: the metrics of the run (same fields as engine.summarize)."""

    total_requests: int
    started: int
    finished: int
    dropped: int
    avg_wait_ticks: float | None  # wait = start tick - arrival tick; None when nothing started
    p50_wait_ticks: int | None
    p95_wait_ticks: int | None
    max_wait_ticks: int | None
    makespan_ticks: int  # tick of the last event
