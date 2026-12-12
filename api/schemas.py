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
